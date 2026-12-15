"""
學籍驗證服務
Student verification service for checking student enrollment status
"""

import asyncio
import logging
from datetime import datetime
from typing import Any, Dict, Mapping, Optional

import requests
from requests.adapters import HTTPAdapter
from requests.packages.urllib3.util.retry import Retry

from app.core.college_mappings import ORIGINAL_ACADEMY_CODES_KEY, normalize_student_academy
from app.core.config import settings
from app.core.exceptions import StudentVerificationError
from app.models.payment_roster import STUDENT_VERIFICATION_STATUS_LABELS, StudentVerificationStatus
from app.services.student_api_cache import basic_key, get_cached_records
from app.services.student_service import StudentService

logger = logging.getLogger(__name__)

# Concurrent SIS lookups across ALL batch verifications: half the shared SIS pool, so
# cold previews (even several at once) never starve logins / review pages.
BATCH_VERIFICATION_CONCURRENCY = 10

_batch_semaphore: Optional[asyncio.Semaphore] = None
_batch_semaphore_loop: Optional[asyncio.AbstractEventLoop] = None


def _get_batch_semaphore() -> asyncio.Semaphore:
    """The process-wide batch cap; rebuilt per event loop since a Semaphore binds to one."""
    global _batch_semaphore, _batch_semaphore_loop
    loop = asyncio.get_running_loop()
    if _batch_semaphore is None or _batch_semaphore_loop is not loop:
        _batch_semaphore = asyncio.Semaphore(BATCH_VERIFICATION_CONCURRENCY)
        _batch_semaphore_loop = loop
    return _batch_semaphore


class StudentVerificationService:
    """學籍驗證服務"""

    def __init__(self):
        self.session = self._create_session()
        self.api_base_url = getattr(settings, "STUDENT_VERIFICATION_API_URL", None)
        self.api_key = getattr(settings, "STUDENT_VERIFICATION_API_KEY", None)
        self.mock_mode = getattr(settings, "STUDENT_VERIFICATION_MOCK_MODE", True)
        self.timeout = 30  # seconds

    def _create_session(self) -> requests.Session:
        """建立HTTP session with retry strategy"""
        session = requests.Session()

        # Retry strategy
        retry_strategy = Retry(
            total=3,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "POST"],
            backoff_factor=1,
        )

        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("http://", adapter)
        session.mount("https://", adapter)

        return session

    def verify_student(self, student_id_number: str, student_name: str) -> Dict[str, Any]:
        """
        驗證學生身分

        Args:
            student_id_number: 學生身分證字號
            student_name: 學生姓名

        Returns:
            Dict[str, Any]: 驗證結果
            {
                "status": StudentVerificationStatus,
                "message": str,
                "student_info": Dict[str, Any],
                "verified_at": datetime,
                "api_response": Dict[str, Any]
            }

        Raises:
            StudentVerificationError: 驗證過程中發生錯誤
        """
        try:
            if self.mock_mode:
                result = self._mock_verification(student_id_number, student_name)
            else:
                result = self._api_verification(student_id_number, student_name)
            # roster generation merges student_info back into application.student_data,
            # so retired academy codes (電資學院 Y) must be remapped here as well. The
            # raw-code provenance stays out: the stored snapshot already holds the
            # basic+term union, which a basic-only copy would overwrite every roster run.
            student_info = normalize_student_academy(result.get("student_info") or {})
            student_info = {k: v for k, v in student_info.items() if k != ORIGINAL_ACADEMY_CODES_KEY}
            return {**result, "student_info": student_info}

        except Exception as e:
            logger.exception(f"Student verification failed for {student_id_number}")
            return {
                "status": StudentVerificationStatus.API_ERROR,
                "message": f"驗證過程發生錯誤: {str(e)}",
                "student_info": {},
                "verified_at": datetime.now(),
                "api_response": {"error": str(e)},
            }

    async def verify_students_cached(self, students: Mapping[str, str]) -> Dict[str, Dict[str, Any]]:
        """Verify many students concurrently from the Redis-cached SIS basic record.

        ``students`` maps 學號 → 姓名; returns 學號 → verification result. Meant for
        read-only previews: a cached record may be up to the SIS cache TTL old, so
        roster generation keeps calling the live ``verify_student``. A SIS failure or
        an unexpected SIS answer is reported as API_ERROR for that student, never guessed;
        only a confirmed 403/404 is NOT_FOUND.
        """
        student_service = StudentService()
        if not student_service.api_enabled:
            return {code: self._api_error_result("學籍 API 未啟用，無法驗證學籍") for code in students}

        codes = list(students)
        # One MGET for every student; only the misses go to SIS (and refill the cache).
        cached = await get_cached_records([basic_key(code) for code in codes])
        semaphore = _get_batch_semaphore()

        async def verify_one(student_code: str, student_name: str) -> Dict[str, Any]:
            key = basic_key(student_code)
            if key in cached:
                record = normalize_student_academy(cached[key])
            else:
                try:
                    async with semaphore:
                        record = await student_service.get_student_basic_info(
                            student_code, fresh=True, raise_unexpected=True
                        )
                except Exception as e:
                    logger.warning("SIS verification failed for %s", student_code, exc_info=True)
                    return self._api_error_result(f"驗證過程發生錯誤: {str(e)}")
            if record is None:
                return self._not_found_result({"source": "sis-cache"})
            result = self._result_from_sis_record(record, student_code, student_name, source="sis-cache")
            info = {k: v for k, v in result["student_info"].items() if k != ORIGINAL_ACADEMY_CODES_KEY}
            return {**result, "student_info": info}

        results = await asyncio.gather(*(verify_one(code, students[code]) for code in codes))
        return dict(zip(codes, results))

    # SIS mock std_studingstatus → 驗證狀態對照（#1141）
    # 1 在學 / 2 應畢 / 3 延畢 → 通過；4 休學；5-6 退學；11 畢業
    _SIS_STATUS_MAP = {
        1: StudentVerificationStatus.VERIFIED,
        2: StudentVerificationStatus.VERIFIED,
        3: StudentVerificationStatus.VERIFIED,
        4: StudentVerificationStatus.SUSPENDED,
        5: StudentVerificationStatus.WITHDRAWN,
        6: StudentVerificationStatus.WITHDRAWN,
        11: StudentVerificationStatus.GRADUATED,
    }

    _STATUS_MESSAGES = {
        StudentVerificationStatus.VERIFIED: "學籍驗證通過",
        StudentVerificationStatus.GRADUATED: "學生已畢業",
        StudentVerificationStatus.SUSPENDED: "學生目前休學中",
        StudentVerificationStatus.WITHDRAWN: "學生已退學",
        StudentVerificationStatus.NOT_FOUND: "查無此學生資料",
    }

    def _mock_verification(self, student_id_number: str, student_name: str) -> Dict[str, Any]:
        """
        模擬驗證 (開發測試用)

        先查詢 mock student API（SIS mock）的真實學籍狀態，讓 dev 環境的
        造冊驗證與 SIS mock 一致（#1141）；SIS mock 不可用時才退回舊的
        「末位數字」啟發式。
        """
        sis_result = self._mock_sis_verification(student_id_number, student_name)
        if sis_result is not None:
            return sis_result
        return self._last_digit_mock_verification(student_id_number, student_name)

    def _mock_sis_verification(self, student_id_number: str, student_name: str) -> Optional[Dict[str, Any]]:
        """以 mock student API 的 std_studingstatus / mgd_title 判定學籍。

        回傳 None 表示 SIS mock 不可用（呼叫端退回末位數字啟發式）；
        查無學生是「確定的」結果，回 NOT_FOUND 而非 None。
        """
        base_url = getattr(settings, "student_api_base_url", None)
        if not base_url:
            return None

        try:
            response = self.session.post(
                f"{base_url}/ScholarshipStudent",
                json={"action": "qrySoaaScholarshipStudent", "stdcode": student_id_number},
                timeout=5,
            )
            payload = response.json()
        except (requests.RequestException, ValueError):
            logger.warning(
                "Mock SIS unreachable for verification of %s; falling back to last-digit heuristic",
                student_id_number,
            )
            return None

        code = payload.get("code")
        data = payload.get("data") or []
        if code not in (200, "200") or not data:
            return self._not_found_result({"mock": True, "source": "mock-student-api", "code": code})

        return self._result_from_sis_record(data[0], student_id_number, student_name, source="mock-student-api")

    def _not_found_result(self, api_response: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "status": StudentVerificationStatus.NOT_FOUND,
            "message": self._STATUS_MESSAGES[StudentVerificationStatus.NOT_FOUND],
            "student_info": {},
            "verified_at": datetime.now(),
            "api_response": api_response,
        }

    @staticmethod
    def _api_error_result(message: str) -> Dict[str, Any]:
        return {
            "status": StudentVerificationStatus.API_ERROR,
            "message": message,
            "student_info": {},
            "verified_at": datetime.now(),
            "api_response": {"error": message},
        }

    def _result_from_sis_record(
        self, record: Dict[str, Any], student_id_number: str, student_name: str, source: str
    ) -> Dict[str, Any]:
        """Map one SIS ScholarshipStudent record (std_studingstatus / mgd_title) to a verification result."""
        raw_status = record.get("std_studingstatus")
        title = str(record.get("mgd_title") or "")

        try:
            status = self._SIS_STATUS_MAP.get(int(raw_status))
        except (TypeError, ValueError):
            status = None
        if status is None:
            # 數字狀態不在對照表時以中文狀態名稱推斷
            if "休" in title:
                status = StudentVerificationStatus.SUSPENDED
            elif "退" in title:
                status = StudentVerificationStatus.WITHDRAWN
            elif "畢" in title:
                status = StudentVerificationStatus.GRADUATED
            else:
                status = StudentVerificationStatus.VERIFIED

        # 保留原始 std_* 欄位供規則評估（roster 的 fresh_api_data 只讀 std_/trm_ 鍵）
        student_info = {
            **record,
            "student_id": student_id_number,
            "name": record.get("std_cname") or student_name,
            "school_name": "國立陽明交通大學",
            "enrollment_status": title or str(raw_status),
            "email": record.get("com_email", ""),
            "phone": record.get("com_cellphone", ""),
            "address": record.get("com_commadd", ""),
        }

        return {
            "status": status,
            "message": f"{self._STATUS_MESSAGES[status]}（SIS mock：{title or raw_status}）",
            "student_info": student_info,
            "verified_at": datetime.now(),
            "api_response": {
                "mock": True,
                "source": source,
                "std_studingstatus": raw_status,
                "mgd_title": title,
            },
        }

    def _last_digit_mock_verification(self, student_id_number: str, student_name: str) -> Dict[str, Any]:
        """
        末位數字啟發式（僅當 SIS mock 不可用時的離線退路）
        根據身分證字號末位數字決定驗證結果
        """
        logger.info(f"Mock verification for {student_id_number} ({student_name})")

        # 根據身分證字號末位數字決定狀態
        last_digit = int(student_id_number[-1]) if student_id_number[-1].isdigit() else 0

        if last_digit <= 6:
            status = StudentVerificationStatus.VERIFIED
            message = "學籍驗證通過"
            # 模擬API回傳的完整學生資料（可能與申請時的資料有差異）
            student_info = {
                "student_id": student_id_number,
                "name": student_name,
                "school_code": "NCTU",
                "school_name": "國立陽明交通大學",
                "department": "資訊工程學系",
                "grade": "博士班二年級",
                "enrollment_status": "在學",
                "enrollment_date": "2022-09-01",
                "gpa": round(3.5 + (last_digit * 0.1), 2),  # 模擬GPA可能有變化
                "email": f"{student_name.replace(' ', '').lower()}@m{last_digit:02d}.nycu.edu.tw",  # 模擬Email可能有更新
                "phone": f"0912-{last_digit:03d}{last_digit:03d}",  # 模擬電話可能有更新
                "address": f"新竹市大學路{last_digit+1000}號",  # 模擬地址可能有更新
                "bank_account": f"12345678{last_digit}",  # 銀行帳號
            }
        elif last_digit == 7:
            status = StudentVerificationStatus.GRADUATED
            message = "學生已畢業"
            student_info = {
                "student_id": student_id_number,
                "name": student_name,
                "graduation_date": "2023-06-30",
                "degree": "博士",
            }
        elif last_digit == 8:
            status = StudentVerificationStatus.SUSPENDED
            message = "學生目前休學中"
            student_info = {
                "student_id": student_id_number,
                "name": student_name,
                "suspension_start": "2024-02-01",
                "suspension_reason": "個人因素",
            }
        elif last_digit == 9:
            status = StudentVerificationStatus.WITHDRAWN
            message = "學生已退學"
            student_info = {
                "student_id": student_id_number,
                "name": student_name,
                "withdrawal_date": "2024-01-15",
                "withdrawal_reason": "志趣不符",
            }
        else:
            status = StudentVerificationStatus.NOT_FOUND
            message = "查無此學生資料"
            student_info = {}

        return {
            "status": status,
            "message": message,
            "student_info": student_info,
            "verified_at": datetime.now(),
            "api_response": {
                "mock": True,
                "last_digit": last_digit,
            },
        }

    def _api_verification(self, student_id_number: str, student_name: str) -> Dict[str, Any]:
        """
        透過API進行真實驗證
        """
        if not self.api_base_url or not self.api_key:
            raise StudentVerificationError(
                "Student verification API is not configured",
                student_id=student_id_number,
            )

        logger.info(f"API verification for {student_id_number} ({student_name})")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        payload = {
            "student_id": student_id_number,
            "student_name": student_name,
        }

        try:
            response = self.session.post(
                f"{self.api_base_url}/verify",
                json=payload,
                headers=headers,
                timeout=self.timeout,
            )

            if response.status_code == 200:
                data = response.json()
                return self._parse_api_response(data, student_id_number)
            elif response.status_code == 404:
                return {
                    "status": StudentVerificationStatus.NOT_FOUND,
                    "message": "查無此學生資料",
                    "student_info": {},
                    "verified_at": datetime.now(),
                    "api_response": response.json() if response.text else {},
                }
            else:
                raise StudentVerificationError(
                    f"API returned status {response.status_code}: {response.text}",
                    student_id=student_id_number,
                )

        except requests.exceptions.Timeout as exc:
            raise StudentVerificationError(
                "Student verification API timeout",
                student_id=student_id_number,
            ) from exc
        except requests.exceptions.ConnectionError as exc:
            raise StudentVerificationError(
                "Cannot connect to student verification API",
                student_id=student_id_number,
            ) from exc
        except requests.exceptions.RequestException as e:
            raise StudentVerificationError(
                f"API request failed: {str(e)}",
                student_id=student_id_number,
            ) from e

    def _parse_api_response(self, data: Dict[str, Any], student_id_number: str) -> Dict[str, Any]:
        """
        解析API回應並轉換為標準格式
        """
        try:
            # 根據API回應格式解析狀態
            api_status = data.get("status", "").lower()

            if api_status in ["active", "enrolled", "在學"]:
                status = StudentVerificationStatus.VERIFIED
                message = "學籍驗證通過"
            elif api_status in ["graduated", "畢業"]:
                status = StudentVerificationStatus.GRADUATED
                message = "學生已畢業"
            elif api_status in ["suspended", "休學"]:
                status = StudentVerificationStatus.SUSPENDED
                message = "學生目前休學中"
            elif api_status in ["withdrawn", "退學"]:
                status = StudentVerificationStatus.WITHDRAWN
                message = "學生已退學"
            else:
                status = StudentVerificationStatus.NOT_FOUND
                message = "學籍狀態未知"

            return {
                "status": status,
                "message": message,
                "student_info": data.get("student_info", {}),
                "verified_at": datetime.now(),
                "api_response": data,
            }

        except Exception as e:
            logger.exception(f"Failed to parse API response for {student_id_number}")
            return {
                "status": StudentVerificationStatus.API_ERROR,
                "message": f"API回應解析錯誤: {str(e)}",
                "student_info": {},
                "verified_at": datetime.now(),
                "api_response": data,
            }

    def batch_verify_students(self, students: list) -> Dict[str, Dict[str, Any]]:
        """
        批次驗證學生

        Args:
            students: 學生清單 [{"id": str, "name": str}, ...]

        Returns:
            Dict[str, Dict[str, Any]]: 驗證結果字典，key為學生ID
        """
        results = {}

        for student in students:
            student_id = student.get("id") or student.get("student_id")
            student_name = student.get("name") or student.get("student_name")

            if not student_id or not student_name:
                logger.warning(f"Invalid student data: {student}")
                continue

            try:
                result = self.verify_student(student_id, student_name)
                results[student_id] = result
            except Exception as e:
                logger.exception(f"Batch verification failed for {student_id}")
                results[student_id] = {
                    "status": StudentVerificationStatus.API_ERROR,
                    "message": f"批次驗證錯誤: {str(e)}",
                    "student_info": {},
                    "verified_at": datetime.now(),
                    "api_response": {"error": str(e)},
                }

        return results

    def is_verification_available(self) -> bool:
        """
        檢查驗證服務是否可用
        """
        if self.mock_mode:
            return True

        if not self.api_base_url or not self.api_key:
            return False

        try:
            response = self.session.get(
                f"{self.api_base_url}/health",
                timeout=5,
            )
            return response.status_code == 200
        except Exception:
            return False

    def get_verification_status_label(self, status: StudentVerificationStatus, locale: str = "zh") -> str:
        """
        取得驗證狀態的顯示標籤
        """
        labels = {
            # zh 文案取自 STUDENT_VERIFICATION_STATUS_LABELS（單一真相來源）
            "zh": STUDENT_VERIFICATION_STATUS_LABELS,
            "en": {
                StudentVerificationStatus.VERIFIED: "Verified",
                StudentVerificationStatus.GRADUATED: "Graduated",
                StudentVerificationStatus.SUSPENDED: "Suspended",
                StudentVerificationStatus.WITHDRAWN: "Withdrawn",
                StudentVerificationStatus.API_ERROR: "API Error",
                StudentVerificationStatus.NOT_FOUND: "Not Found",
            },
        }

        return labels.get(locale, labels["zh"]).get(status, str(status.value))
