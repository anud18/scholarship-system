"use client";

import React, { useState, useEffect, useMemo, useRef } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Checkbox } from "@/components/ui/checkbox";
import { DynamicApplicationForm } from "@/components/dynamic-application-form";
import { FilePreviewDialog } from "@/components/file-preview-dialog";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import { Separator } from "@/components/ui/separator";
import { Input } from "@/components/ui/input";
import { FileUpload } from "@/components/file-upload";
import {
  Award,
  ChevronLeft,
  Send,
  Save,
  Loader2,
  CheckCircle,
  AlertCircle,
  Info,
  FileText,
  Eye,
  User,
  CreditCard,
  X,
} from "lucide-react";
import api, {
  ScholarshipType,
  ScholarshipFormConfig,
  ApplicationCreate,
  Application,
} from "@/lib/api";
import {
  isFixedBankDocumentRequired,
  resolveFixedFormText,
  type FixedFormText,
} from "@/lib/utils/fixed-form-text";
import { logger } from "@/lib/utils/logger";
import {
  getRealSubTypes,
  isApplyableScholarship,
} from "@/lib/scholarship-eligibility";
import { clsx } from "@/lib/utils";
import {
  buildApplicationFormFields,
  isValidTaiwanMobile,
  TAIWAN_MOBILE_MESSAGE,
} from "@/lib/utils/application-helpers";
import { calculateFormProgress } from "@/lib/utils/application-progress";
import { PROFILE_OWNED_FIELD_SOURCES } from "@/lib/utils/profile-owned-fields";
import { uppercaseInputValue } from "@/lib/utils/uppercase-input";
import { uploadErrorWithFileName } from "@/lib/utils/upload-error";
import { useApplications } from "@/hooks/use-applications";
import { useStudentProfile } from "@/hooks/use-student-profile";
import {
  validateAdvisorInfo,
  validateBankInfo,
  validateAdvisorEmail,
  sanitizeAdvisorInfo,
  sanitizeBankInfo,
} from "@/lib/validations/user-profile";
import { toast } from "sonner";

interface ScholarshipApplicationStepProps {
  onBack: () => void;
  onComplete: () => void;
  locale: "zh" | "en";
  userId: number;
  editingApplication?: Application | null;
}

// Shape of `submitted_form_data.documents[]` entries restored when loading a
// previously-saved application draft. Same shape as DocumentPayload used
// elsewhere; duplicated here because the parent module doesn't export one.
interface SubmittedDocumentPayload {
  file_id?: string | number;
  id?: string | number;
  filename?: string;
  original_filename?: string;
  file_size?: number;
  mime_type?: string;
  document_type?: string;
  file_path?: string;
  download_url?: string;
  is_verified?: boolean;
  upload_time?: string;
  document_id?: string;
}

// Files in dynamicFileData are normalized to UploadedFileLike at restore time
// (see line ~610), so we narrow the `isUploaded` check via a localized type.
type FileWithUploadedFlag = File & { isUploaded?: boolean };

// The manual preference-ordering (排志願) UI is temporarily hidden per business
// decision (2026-06). While hidden, students no longer rank their selected
// sub-types by hand; instead MOE (moe_1w) is automatically unified as the first
// preference when it is selected alongside another sub-type. Flip this flag back
// to `true` to restore the manual ▲▼ ordering controls.
const SHOW_PREFERENCE_ORDERING = false;
const FORCED_FIRST_PREFERENCE = "moe_1w";

// Reorders the derived preference list so that MOE (moe_1w) leads when the
// manual ordering UI is hidden. No-op when the UI is shown, when fewer than two
// sub-types are selected, or when moe_1w is not among them. Returns a new array
// (never mutates the input).
const applyForcedPreferenceOrder = (prefs: string[]): string[] => {
  if (SHOW_PREFERENCE_ORDERING) return prefs;
  if (prefs.length < 2 || !prefs.includes(FORCED_FIRST_PREFERENCE)) return prefs;
  return [
    FORCED_FIRST_PREFERENCE,
    ...prefs.filter(p => p !== FORCED_FIRST_PREFERENCE),
  ];
};

// 說明文字 of one built-in 個人資料 item, mirroring the help text rendering of
// DynamicApplicationForm. Multi-line (the advisor notes are one per line).
const FixedItemHelpText = ({
  text,
  className = "text-sm",
}: {
  text: string;
  className?: string;
}) => {
  if (!text) return null;
  return (
    <p className={`${className} text-muted-foreground whitespace-pre-line`}>
      {text}
    </p>
  );
};

export function ScholarshipApplicationStep({
  onBack,
  onComplete,
  locale,
  userId,
  editingApplication,
}: ScholarshipApplicationStepProps) {
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [scholarshipOptions, setScholarshipOptions] = useState<
    ScholarshipType[]
  >([]);
  const eligibleScholarships = useMemo(
    () => scholarshipOptions.filter(isApplyableScholarship),
    [scholarshipOptions]
  );
  const [editingSubTypeNotice, setEditingSubTypeNotice] = useState<
    string | null
  >(null);
  const [selectedScholarship, setSelectedScholarship] =
    useState<ScholarshipType | null>(null);
  const [selectedSubTypes, setSelectedSubTypes] = useState<string[]>([]);
  const [subTypePreferences, setSubTypePreferences] = useState<string[]>([]);
  const [dynamicFormData, setDynamicFormData] = useState<Record<string, any>>(
    {}
  );
  const [dynamicFileData, setDynamicFileData] = useState<
    Record<string, File[]>
  >({});
  const [error, setError] = useState<string | null>(null);
  // Form config of the scholarship whose 固定欄位/固定文件 text the 個人資料
  // section shows — see the loader effect below.
  const [fixedFormConfig, setFixedFormConfig] =
    useState<ScholarshipFormConfig | null>(null);

  // Personal info states
  const {
    profile,
    userInfo,
    studentInfo,
    refresh: refreshProfile,
  } = useStudentProfile();
  const [advisorName, setAdvisorName] = useState("");
  const [advisorEmail, setAdvisorEmail] = useState("");
  const [advisorNycuId, setAdvisorNycuId] = useState("");
  const [accountNumber, setAccountNumber] = useState("");
  const [bankDocumentFiles, setBankDocumentFiles] = useState<File[]>([]);
  const [existingBankDocument, setExistingBankDocument] = useState<
    string | null
  >(null);
  const [advisorErrors, setAdvisorErrors] = useState<string[]>([]);
  const [bankErrors, setBankErrors] = useState<string[]>([]);
  const [emailValidationError, setEmailValidationError] = useState("");
  const [savingPersonalInfo, setSavingPersonalInfo] = useState(false);
  const [isPersonalInfoDirty, setIsPersonalInfoDirty] = useState(false);
  const [showBankDocPreview, setShowBankDocPreview] = useState(false);
  const [bankDocPreviewFile, setBankDocPreviewFile] = useState<{
    url: string;
    filename: string;
    type: string;
  } | null>(null);
  const personalInfoSectionRef = useRef<HTMLDivElement>(null);
  const savedApplicationIdRef = useRef<number | null>(null);
  // Restore an editing application into local state only once per id: the
  // uploads inside a save trigger fetchApplications, and a mid-save re-run of
  // the restore effect would rebuild dynamicFileData from server data,
  // dropping files the student added but has not saved yet.
  const restoredEditingIdRef = useRef<number | null>(null);

  // Submit preview dialog
  const [showSubmitPreview, setShowSubmitPreview] = useState(false);

  // Terms document states
  const [showTermsPreview, setShowTermsPreview] = useState(false);
  const [agreedToTerms, setAgreedToTerms] = useState(false);
  const [termsPreviewFile, setTermsPreviewFile] = useState<{
    url: string;
    filename: string;
    type: string;
  } | null>(null);

  const {
    createApplication,
    uploadDocument,
    submitApplication: submitApplicationApi,
    updateApplication,
    fetchApplications,
  } = useApplications();

  const t = {
    zh: {
      title: "填寫資料與申請獎學金",
      subtitle: "填寫個人資料、選擇獎學金類型並完成申請",
      personalInfoTitle: "個人資料",
      advisorInfo: "指導教授資訊",
      advisorInfoNotes: [
        "如有超過一位指導教授或共同指導，請填寫一位主要指導教授。",
        "申請教育部博士生獎學金之學生，請填寫可提供每月$5000元配合款的指導教授。（每年配合款經費金額將配合教育部相關規定，採滾動式調整。）",
        "如無指導教授或指導教授為兼任老師無單一入口網權限須請系主任或所長代為簽核。",
      ],
      advisorName: "教授姓名",
      advisorNamePlaceholder: "請輸入指導教授姓名",
      advisorEmail: "教授 Email",
      advisorEmailPlaceholder: "professor@nycu.edu.tw",
      advisorId: "指導教授本校人事編號（請向指導教授確認）",
      advisorIdPlaceholder: "請輸入指導教授本校人事編號",
      bankInfo: "郵局帳號資訊",
      accountNumber: "郵局局號加帳號共 14 碼(限本人)",
      accountNumberPlaceholder: "請輸入 14 碼郵局帳號",
      bankDocument: "存摺封面",
      bankDocumentRequired: "請上傳存摺封面",
      documentUploaded: "已上傳文件",
      preview: "預覽",
      deleteBankDoc: "刪除",
      fileFormats: "支援格式：JPG, JPEG, PNG, PDF",
      fileSizeLimit: "檔案大小限制：10MB",
      savePersonalInfo: "儲存個人資料",
      personalInfoSaved: "個人資料已儲存",
      personalInfoSaveFailed: "儲存個人資料失敗",
      saved: "已儲存",
      selectScholarship: "選擇獎學金",
      selectScholarshipPlaceholder: "請選擇要申請的獎學金",
      selectPrograms: "選擇申請項目",
      programsRequired: "請至少選擇一個申請項目",
      subTypesClosedUnticked: "本次未開放申請，已取消勾選",
      formProgress: "表單完成度",
      completeAllRequired: "請完成所有必填項目",
      savePersonalInfoFirst:
        "請先填寫上方的指導教授資訊、郵局帳號並上傳存摺封面，再按「儲存個人資料」後才能提交申請",
      goToPersonalInfo: "前往個人資料",
      saveDraft: "暫存草稿（請按「提交申請」才會正式送出）",
      submitApplication: "提交申請",
      backButton: "返回上一步",
      submitting: "提交中...",
      saving: "儲存中...",
      loading: "載入中...",
      loadError: "載入獎學金資料失敗",
      submitSuccess: "申請提交成功！",
      submitError: "提交申請時發生錯誤",
      draftSaved: "草稿已儲存",
      singleSelection: "單選模式",
      multipleSelection: "可選擇多個項目",
      hierarchicalSelection: "請依序選擇項目（需按順序選取）",
      selectPrevious: "請先選擇前面的項目",
      eligible: "符合資格",
      notEligible: "不符合資格",
      scholarshipInfo: "獎學金資訊",
      applicationPeriod: "申請期間",
      termsAvailable: "此獎學金有申請條款文件",
      viewTerms: "查看申請條款",
      agreeTerms: "我已閱讀並同意申請條款",
      mustAgreeTerms: "請先閱讀並同意申請條款",
      // Personal info section headings
      personalInfoSectionTitle: "指導教授資訊與本人郵局帳號資料",
      personalInfoSectionDescription: "請填寫指導教授資訊與學生本人郵局帳號資料",
      // Scholarship application section headings
      applyForScholarship: "申請獎學金",
      applyForScholarshipDescription: "選擇獎學金類型並填寫申請資料",
      // Sub-type preference ordering
      preferenceOrderInstruction: "選擇志願序（請按 ▲▼ 箭頭調整志願序）",
      // Toast messages
      documentDeleted: "文件已刪除",
      deleteFailed: "刪除失敗",
      // Submit preview dialog
      submitPreview: {
        title: "申請資料預覽",
        description: "請確認以下資料無誤後再送出申請",
        studentInfo: "學籍資料",
        name: "姓名",
        studentId: "學號",
        department: "系所",
        degree: "學位",
        enrollment: "入學年度學期",
        personalInfo: "個人資料",
        uploadedDocuments: "上傳文件",
        uploaded: "已上傳",
        notUploaded: "未上傳",
        pending: "待上傳",
        previewBtn: "預覽",
        scholarshipApplication: "申請獎學金",
        scholarship: "獎學金",
        programs: "申請項目",
        preferenceOrder: "志願序",
        warning: "送出後將無法修改申請內容，請確認資料無誤。",
        goBack: "返回修改",
        confirmSubmit: "確認送出",
      },
      // Degree map (preview dialog)
      degreeShort: {
        博士: "博士",
        碩士: "碩士",
        學士: "學士",
      } as Record<string, string>,
    },
    en: {
      title: "Fill Info & Apply for Scholarship",
      subtitle: "Fill personal information, select scholarship type and apply",
      personalInfoTitle: "Personal Information",
      advisorInfo: "Advisor Information",
      advisorInfoNotes: [
        "If you have more than one advisor or co-advisors, please list one primary advisor.",
        "Applicants for the MOE PhD Scholarship should list an advisor who can provide a monthly matching fund of $5,000 (the annual matching amount will be adjusted according to MOE regulations).",
        "If you have no advisor, or your advisor is an adjunct instructor without single sign-on access, please ask your department chair or institute director to sign on your behalf.",
      ],
      advisorName: "Advisor Name",
      advisorNamePlaceholder: "Enter advisor's name",
      advisorEmail: "Advisor Email",
      advisorEmailPlaceholder: "professor@nycu.edu.tw",
      advisorId: "Advisor NYCU ID",
      advisorIdPlaceholder: "Enter advisor's NYCU personnel ID",
      bankInfo: "Post Office Account",
      accountNumber: "Post Office Account (14 digits)",
      accountNumberPlaceholder: "Enter 14-digit post office account number",
      bankDocument: "Passbook Cover",
      bankDocumentRequired: "Please upload the passbook cover",
      documentUploaded: "Document Uploaded",
      preview: "Preview",
      deleteBankDoc: "Delete",
      fileFormats: "Supported formats: JPG, JPEG, PNG, PDF",
      fileSizeLimit: "File size limit: 10MB",
      savePersonalInfo: "Save Personal Info",
      personalInfoSaved: "Personal info saved",
      personalInfoSaveFailed: "Failed to save personal info",
      saved: "Saved",
      selectScholarship: "Select Scholarship",
      selectScholarshipPlaceholder: "Please select a scholarship to apply",
      selectPrograms: "Select Programs",
      programsRequired: "Please select at least one program",
      subTypesClosedUnticked:
        "not open in this round, so it has been deselected",
      formProgress: "Form Completion",
      completeAllRequired: "Please complete all required fields",
      savePersonalInfoFirst:
        'Fill in the advisor and post office account information above, upload the passbook cover, and click "Save Personal Info" before submitting',
      goToPersonalInfo: "Go to personal info",
      saveDraft: 'Save Draft (Click "Submit Application" to officially submit)',
      submitApplication: "Submit Application",
      backButton: "Back",
      submitting: "Submitting...",
      saving: "Saving...",
      loading: "Loading...",
      loadError: "Failed to load scholarship data",
      submitSuccess: "Application submitted successfully!",
      submitError: "Error submitting application",
      draftSaved: "Draft saved successfully",
      singleSelection: "Single selection",
      multipleSelection: "Multiple selections allowed",
      hierarchicalSelection:
        "Please select items in order (sequential selection required)",
      selectPrevious: "Select previous items first",
      eligible: "Eligible",
      notEligible: "Not Eligible",
      scholarshipInfo: "Scholarship Information",
      applicationPeriod: "Application Period",
      termsAvailable: "This scholarship has application terms document",
      viewTerms: "View Application Terms",
      agreeTerms: "I have read and agree to the application terms",
      mustAgreeTerms: "Please read and agree to the application terms first",
      // Personal info section headings
      personalInfoSectionTitle: "Advisor & Bank Account Information",
      personalInfoSectionDescription:
        "Please provide advisor information and bank account details",
      // Scholarship application section headings
      applyForScholarship: "Apply for Scholarship",
      applyForScholarshipDescription:
        "Select scholarship type and fill in application details",
      // Sub-type preference ordering
      preferenceOrderInstruction:
        "Set Preference Order (use ▲▼ arrows to reorder)",
      // Toast messages
      documentDeleted: "Document deleted",
      deleteFailed: "Delete failed",
      // Submit preview dialog
      submitPreview: {
        title: "Application Preview",
        description:
          "Please verify the following information before submitting",
        studentInfo: "Student Information",
        name: "Name",
        studentId: "Student ID",
        department: "Department",
        degree: "Degree",
        enrollment: "Enrollment",
        personalInfo: "Personal Information",
        uploadedDocuments: "Uploaded Documents",
        uploaded: "Uploaded",
        notUploaded: "Not uploaded",
        pending: "Pending",
        previewBtn: "Preview",
        scholarshipApplication: "Scholarship Application",
        scholarship: "Scholarship",
        programs: "Programs",
        preferenceOrder: "Preference Order",
        warning:
          "You cannot modify the application after submission. Please verify all information is correct.",
        goBack: "Go Back",
        confirmSubmit: "Confirm Submit",
      },
      // Degree map (preview dialog)
      degreeShort: {
        博士: "PhD",
        碩士: "Master",
        學士: "Bachelor",
      } as Record<string, string>,
    },
  };

  const text = t[locale];

  // The 個人資料 section is rendered here, not by DynamicApplicationForm (which
  // skips `is_fixed` items), so the admin's edits of the 固定欄位/固定文件 in
  // 審核管理 have to be read off the form config explicitly. The i18n table
  // above is only the offline fallback — the backend's built-in defaults
  // (ApplicationFieldService._create_fixed_*) carry the same strings, so the
  // admin edits exactly what the student reads.
  const fixedFormDefaults: FixedFormText = {
    fields: {
      postal_account: {
        label: text.accountNumber,
        placeholder: text.accountNumberPlaceholder,
        helpText: "",
      },
      advisor_name: {
        label: text.advisorName,
        placeholder: text.advisorNamePlaceholder,
        helpText: text.advisorInfoNotes.join("\n"),
      },
      advisor_email: {
        label: text.advisorEmail,
        placeholder: text.advisorEmailPlaceholder,
        helpText: "",
      },
      advisor_nycu_id: {
        label: text.advisorId,
        placeholder: text.advisorIdPlaceholder,
        helpText: "",
      },
    },
    bankDocument: {
      label: text.bankDocument,
      description: `${text.fileFormats}\n${text.fileSizeLimit}`,
    },
  };
  const fixedText = resolveFixedFormText(
    fixedFormConfig,
    locale,
    fixedFormDefaults
  );
  const isBankDocumentRequired = isFixedBankDocumentRequired(fixedFormConfig);
  // 已儲存 = the saved profile satisfies every 個人資料 requirement and nothing
  // has been edited since. Derived rather than stored so that switching to a
  // scholarship that requires the 存摺封面, or deleting the passbook, drops
  // the badge (and re-disables 提交申請) without any effect ordering.
  const personalInfoSaved =
    !isPersonalInfoDirty &&
    Boolean(
      profile?.advisor_name &&
        profile?.advisor_email &&
        profile?.advisor_nycu_id &&
        profile?.account_number
    ) &&
    (!isBankDocumentRequired || Boolean(profile?.bank_document_photo_url));
  // 教授姓名's 說明文字 holds the 指導教授 notes, one per line. They render as
  // the numbered list directly under the 指導教授資訊 heading — where students
  // have always read them — not under the 教授姓名 input.
  const advisorNotes = fixedText.fields.advisor_name.helpText
    .split("\n")
    .map(line => line.trim())
    .filter(Boolean);

  // Populate personal info from profile
  useEffect(() => {
    if (profile) {
      setAdvisorName(profile.advisor_name || "");
      setAdvisorEmail(profile.advisor_email || "");
      setAdvisorNycuId(profile.advisor_nycu_id || "");
      setAccountNumber(profile.account_number || "");
      setExistingBankDocument(profile.bank_document_photo_url || null);
    }
  }, [profile]);

  const handleAdvisorEmailChange = (email: string) => {
    setAdvisorEmail(email);
    setEmailValidationError("");
    setIsPersonalInfoDirty(true);
    if (advisorErrors.length > 0) setAdvisorErrors([]);
    if (email.trim() !== "") {
      const validation = validateAdvisorEmail(email);
      if (!validation.isValid)
        setEmailValidationError(validation.errors[0] || "");
    }
  };

  const handleSavePersonalInfo = async () => {
    const advisorValid = validateAdvisorInfo({
      advisor_name: advisorName,
      advisor_email: advisorEmail,
      advisor_nycu_id: advisorNycuId,
    });
    setAdvisorErrors(advisorValid.errors);
    const bankValid = validateBankInfo({ account_number: accountNumber });
    const isBankDocumentMissing =
      isBankDocumentRequired &&
      !existingBankDocument &&
      bankDocumentFiles.length === 0;
    setBankErrors(
      isBankDocumentMissing
        ? [...bankValid.errors, text.bankDocumentRequired]
        : bankValid.errors
    );
    if (!advisorValid.isValid || !bankValid.isValid || isBankDocumentMissing)
      return;

    setSavingPersonalInfo(true);
    try {
      const advisorData = sanitizeAdvisorInfo({
        advisor_name: advisorName,
        advisor_email: advisorEmail,
        advisor_nycu_id: advisorNycuId,
      });
      const advisorResp = await api.userProfiles.updateAdvisorInfo({
        ...advisorData,
        change_reason: "Updated in scholarship application wizard",
      });
      if (!advisorResp.success)
        throw new Error(advisorResp.message || "Failed to update advisor info");

      const bankData = sanitizeBankInfo({ account_number: accountNumber });
      const bankResp = await api.userProfiles.updateBankInfo({
        ...bankData,
        change_reason: "Updated in scholarship application wizard",
      });
      if (!bankResp.success)
        throw new Error(bankResp.message || "Failed to update bank info");

      if (bankDocumentFiles.length > 0) {
        const uploadResp = await api.userProfiles.uploadBankDocumentFile(
          bankDocumentFiles[0]
        );
        if (!uploadResp.success)
          throw new Error(uploadResp.message || "Failed to upload document");
      }

      await refreshProfile();
      setIsPersonalInfoDirty(false);
      toast.success(text.personalInfoSaved);
    } catch (err: unknown) {
      toast.error((err instanceof Error ? err.message : text.personalInfoSaveFailed));
    } finally {
      setSavingPersonalInfo(false);
    }
  };

  const handlePreviewBankDocument = () => {
    if (!existingBankDocument) return;
    const filename =
      existingBankDocument.split("/").pop()?.split("?")[0] || "bank_document";
    const token = localStorage.getItem("auth_token") || "";
    const previewParams = new URLSearchParams({
      fileId: filename,
      filename,
      type: "bank_document",
      token,
      userId: String(userId),
    });
    const previewUrl = `/api/v1/preview?${previewParams.toString()}`;
    let fileTypeDisplay = "other";
    if (filename.toLowerCase().endsWith(".pdf"))
      fileTypeDisplay = "application/pdf";
    else if (
      [".jpg", ".jpeg", ".png"].some(ext =>
        filename.toLowerCase().endsWith(ext)
      )
    )
      fileTypeDisplay = "image";
    setBankDocPreviewFile({ url: previewUrl, filename, type: fileTypeDisplay });
    setShowBankDocPreview(true);
  };

  const handleDeleteBankDocument = async () => {
    try {
      const response = await api.userProfiles.deleteBankDocument();
      if (response.success) {
        toast.success(text.documentDeleted);
        setExistingBankDocument(null);
        // A file picked before the delete would otherwise satisfy the
        // 儲存個人資料 gate and silently re-upload the document just removed.
        setBankDocumentFiles([]);
        await refreshProfile();
      } else {
        throw new Error(response.message || "Delete failed");
      }
    } catch (err: unknown) {
      toast.error((err instanceof Error ? err.message : text.deleteFailed));
    }
  };

  useEffect(() => {
    loadEligibleScholarships();
  }, []);

  // The 個人資料 section sits above the scholarship picker, so before a choice
  // is made it shows the first eligible scholarship's fixed-item text rather
  // than the built-in defaults — the admin's renames are per scholarship type
  // and a real config is the better guess. A failed fetch keeps the defaults:
  // the labels are cosmetic and must never block the wizard.
  const fixedTextScholarshipCode =
    selectedScholarship?.code ?? eligibleScholarships[0]?.code ?? null;
  useEffect(() => {
    if (!fixedTextScholarshipCode) {
      setFixedFormConfig(null);
      return;
    }
    let isStale = false;
    api.applicationFields
      .getFormConfig(fixedTextScholarshipCode)
      .then(response => {
        if (isStale) return;
        if (!response.success || !response.data) {
          throw new Error(response.message || "empty form config");
        }
        setFixedFormConfig(response.data);
      })
      .catch((err: unknown) => {
        if (isStale) return;
        logger.warn("Failed to load fixed-field text from form config", {
          scholarshipType: fixedTextScholarshipCode,
          error: err instanceof Error ? err.message : String(err),
        });
        setFixedFormConfig(null);
      });
    return () => {
      isStale = true;
    };
  }, [fixedTextScholarshipCode]);

  useEffect(() => {
    setSubTypePreferences(prev => {
      const kept = prev.filter(st => selectedSubTypes.includes(st));
      const newOnes = selectedSubTypes.filter(st => !prev.includes(st));
      return applyForcedPreferenceOrder([...kept, ...newOnes]);
    });
  }, [selectedSubTypes]);

  // Load editing application data
  useEffect(() => {
    if (editingApplication && scholarshipOptions.length > 0) {
      if (restoredEditingIdRef.current === editingApplication.id) return;
      restoredEditingIdRef.current = editingApplication.id ?? null;

      // Find and set the scholarship
      const scholarship = eligibleScholarships.find(
        s => s.code === editingApplication.scholarship_type
      );
      if (scholarship) {
        setSelectedScholarship(scholarship);
      } else {
        const blockedReasons = (
          scholarshipOptions.find(
            s => s.code === editingApplication.scholarship_type
          )?.errors ?? []
        )
          .filter(rule => !rule.sub_type)
          .map(rule => rule.message);
        if (blockedReasons.length > 0) {
          setEditingSubTypeNotice(blockedReasons.join("；"));
        }
      }

      // Load sub-types. The admin's current opening wins over what was saved,
      // so a sub-type closed since then is unticked with a visible notice.
      if (
        editingApplication.scholarship_subtype_list &&
        editingApplication.scholarship_subtype_list.length > 0
      ) {
        const closed = (scholarship?.closed_sub_types ?? []).filter(
          st =>
            st.value &&
            editingApplication.scholarship_subtype_list?.includes(st.value)
        );
        const validSubTypes =
          editingApplication.scholarship_subtype_list.filter(
            st =>
              st !== "general" &&
              !closed.some(closedSt => closedSt.value === st)
          );
        setSelectedSubTypes(validSubTypes);
        if (closed.length > 0) {
          const labels = closed
            .map(st => (locale === "zh" ? st.label : st.label_en))
            .join("、");
          setEditingSubTypeNotice(`${labels} ${text.subTypesClosedUnticked}`);
        }
      }

      // Load form data
      const formData =
        editingApplication.submitted_form_data ||
        editingApplication.form_data ||
        {};
      if (formData.fields) {
        const existingFormData: Record<string, any> = {};
        Object.entries(formData.fields).forEach(
          ([fieldId, fieldData]: [string, any]) => {
            // The postal account is sourced only from the dedicated
            // `accountNumber` state (hydrated from the profile); skip the
            // folded-in copy so it can't drift into dynamicFormData.
            if (fieldId === "account_number") return;
            // 郵局帳號/指導教授 live on the profile. Older drafts may hold a
            // copy leaked from another student's prefill (#1443); dropping
            // it here means the next save writes a clean form.
            if (Object.hasOwn(PROFILE_OWNED_FIELD_SOURCES, fieldId)) return;
            if (
              fieldData &&
              typeof fieldData === "object" &&
              "value" in fieldData
            ) {
              existingFormData[fieldId] = fieldData.value;
            }
          }
        );
        setDynamicFormData(existingFormData);
      }

      // Load file data
      if (formData.documents) {
        const existingFileData: Record<string, File[]> = {};
        const previewAppId =
          editingApplication?.id ?? savedApplicationIdRef.current;
        const previewToken = localStorage.getItem("auth_token") || "";
        formData.documents.forEach((doc: SubmittedDocumentPayload) => {
          // file_id is stamped by the backend integrator only when an
          // ApplicationFile row actually exists. An entry without it is a
          // phantom (the metadata was saved but the upload failed) — restoring
          // it would show an "uploaded" file that no reviewer can ever see,
          // and the isUploaded flag would suppress re-upload forever.
          if (doc.document_id && doc.original_filename && (doc.file_id ?? doc.id)) {
            // Build a SAME-ORIGIN preview URL through the Next /api/v1/preview
            // proxy from file_id, so the iframe never depends on the backend's
            // file_path — that can be an absolute http://localhost:8000 URL when
            // the deployment's BASE_URL is misconfigured (observed on staging),
            // which the browser cannot load (blank preview).
            const lowerName = doc.original_filename.toLowerCase();
            const proxyType = lowerName.endsWith(".pdf")
              ? "pdf"
              : [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"].some(ext =>
                    lowerName.endsWith(ext)
                  )
                ? "image"
                : "";
            const previewUrl =
              doc.file_id && previewAppId
                ? `/api/v1/preview?fileId=${encodeURIComponent(
                    String(doc.file_id)
                  )}&filename=${encodeURIComponent(
                    doc.original_filename
                  )}&type=${proxyType}&applicationId=${previewAppId}&token=${encodeURIComponent(
                    previewToken
                  )}`
                : undefined;
            const fileData = {
              id: doc.file_id || doc.id,
              filename: doc.filename || doc.original_filename,
              original_filename: doc.original_filename,
              file_size: doc.file_size,
              mime_type: doc.mime_type,
              file_type: doc.document_type,
              file_path: doc.file_path,
              download_url: doc.download_url,
              // same-origin proxy URL preferred by FileUpload.getFilePreviewUrl
              url: previewUrl,
              is_verified: doc.is_verified,
              uploaded_at: doc.upload_time,
              name: doc.original_filename,
              size: doc.file_size || 0,
              originalSize: doc.file_size || 0,
              type: doc.mime_type || "application/octet-stream",
              isUploaded: true,
            };
            existingFileData[doc.document_id] = [fileData as unknown as File];
          }
        });
        setDynamicFileData(existingFileData);
      }

      // Set agreed to terms
      if (editingApplication.agree_terms) {
        setAgreedToTerms(true);
      }
    }
  }, [editingApplication, scholarshipOptions, eligibleScholarships]);

  const loadEligibleScholarships = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await api.scholarships.getEligible();
      if (response.success && response.data) {
        setScholarshipOptions(response.data);
      } else {
        setError(response.message || text.loadError);
      }
    } catch (err: unknown) {
      setError((err instanceof Error ? err.message : text.loadError));
    } finally {
      setLoading(false);
    }
  };

  const realSubTypes = getRealSubTypes(selectedScholarship);

  // Derived synchronously from the form config the fixed-text loader already
  // holds, so a late response can never overwrite a newer result (提交申請 is
  // gated on this). While that config still belongs to a previously selected
  // scholarship — or failed to load — progress reads 0.
  const selectedFormConfig =
    selectedScholarship &&
    fixedFormConfig?.scholarship_type === selectedScholarship.code
      ? fixedFormConfig
      : null;
  const formProgress = selectedFormConfig
    ? calculateFormProgress({
        fields: selectedFormConfig.fields,
        documents: selectedFormConfig.documents,
        formData: dynamicFormData,
        fileData: dynamicFileData,
        // Sub-type selection is required only when the scholarship offers one
        hasSubTypeChoice: realSubTypes.length > 0,
        selectedSubTypeCount: selectedSubTypes.length,
        isPersonalInfoSaved: personalInfoSaved,
      })
    : 0;

  // Auto-select the sole eligible sub-type. With exactly one real choice,
  // leaving it unselected strands the form below 100% (sub-type is a required
  // progress item) and would otherwise fall back to the invalid "general"
  // category at submit. Depend on the whole scholarship object so switching to
  // a different single-sub-type scholarship re-selects correctly.
  useEffect(() => {
    const realSubTypes = getRealSubTypes(selectedScholarship);
    if (realSubTypes.length !== 1) return;
    const onlyValue = realSubTypes[0].value;
    if (!onlyValue) return;
    setSelectedSubTypes(prev => (prev.length > 0 ? prev : [onlyValue]));
  }, [selectedScholarship]);

  const handleScholarshipChange = (configurationId: string) => {
    // Identify by configuration_id, not code: the same scholarship type can have
    // several concurrently-eligible year configs (e.g. 114 + 115) that share one
    // type code, so code is not a unique selection key.
    const scholarship = eligibleScholarships.find(
      s => String(s.configuration_id) === configurationId
    );
    setSelectedScholarship(scholarship || null);
    setSelectedSubTypes([]);
    setDynamicFormData({});
    setDynamicFileData({});
    setAgreedToTerms(false); // Reset terms agreement when scholarship changes
    // The draft saved for the PREVIOUS scholarship must not be reused —
    // save/submit would otherwise overwrite it with the new scholarship's data.
    savedApplicationIdRef.current = null;
  };

  const handlePreviewTerms = () => {
    if (!selectedScholarship || !selectedScholarship.terms_document_url) return;

    // Get token from localStorage for authentication
    const token =
      typeof window !== "undefined" ? localStorage.getItem("auth_token") : null;

    // Append token as query parameter for iframe authentication
    const previewUrl = `/api/v1/preview/terms?scholarshipType=${selectedScholarship.code}${token ? `&token=${encodeURIComponent(token)}` : ""}`;

    setTermsPreviewFile({
      url: previewUrl,
      filename: `${selectedScholarship.name}_申請條款.pdf`,
      type: "application/pdf",
    });
    setShowTermsPreview(true);
  };

  const handleCloseTermsPreview = () => {
    setShowTermsPreview(false);
    setTermsPreviewFile(null);
  };

  const handleSubTypeSelection = (subTypeValue: string) => {
    if (!selectedScholarship) return;

    const selectionMode =
      selectedScholarship.sub_type_selection_mode || "multiple";
    let newSelected: string[] = [];

    switch (selectionMode) {
      case "single":
        newSelected = selectedSubTypes.includes(subTypeValue)
          ? []
          : [subTypeValue];
        break;
      case "hierarchical":
        const orderedValues = getRealSubTypes(selectedScholarship)
          .map(st => st.value!)
          .filter(Boolean);

        if (selectedSubTypes.includes(subTypeValue)) {
          const indexToRemove = selectedSubTypes.indexOf(subTypeValue);
          newSelected = selectedSubTypes.slice(0, indexToRemove);
        } else {
          const expectedIndex = selectedSubTypes.length;
          const expectedValue = orderedValues[expectedIndex];
          if (subTypeValue === expectedValue) {
            newSelected = [...selectedSubTypes, subTypeValue];
          } else {
            newSelected = selectedSubTypes;
          }
        }
        break;
      case "multiple":
      default:
        newSelected = selectedSubTypes.includes(subTypeValue)
          ? selectedSubTypes.filter(t => t !== subTypeValue)
          : [...selectedSubTypes, subTypeValue];
        break;
    }

    setSelectedSubTypes(newSelected);
  };

  const handleMovePreference = (index: number, direction: "up" | "down") => {
    setSubTypePreferences(prev => {
      const newPrefs = [...prev];
      const targetIndex = direction === "up" ? index - 1 : index + 1;
      if (targetIndex < 0 || targetIndex >= newPrefs.length) return prev;
      [newPrefs[index], newPrefs[targetIndex]] = [
        newPrefs[targetIndex],
        newPrefs[index],
      ];
      return newPrefs;
    });
  };

  // Upload every file the student added this session exactly once. Files are
  // flagged `isUploaded` after a successful upload (restored draft files carry
  // the flag already), so repeated 儲存草稿/提交 clicks never re-send the same
  // file — duplicates showed up in the college export as 成績 1..N of one PDF.
  // The per-file list refresh is skipped; one refresh after the loop suffices.
  const uploadPendingDocuments = async (applicationId: number) => {
    let uploadedCount = 0;
    for (const [docType, files] of Object.entries(dynamicFileData)) {
      for (const file of files) {
        const pendingFile = file as FileWithUploadedFlag;
        if (pendingFile.isUploaded) continue;
        try {
          await uploadDocument(applicationId, file, docType, {
            refreshList: false,
          });
        } catch (error: unknown) {
          throw uploadErrorWithFileName(file.name, error);
        }
        pendingFile.isUploaded = true;
        uploadedCount += 1;
      }
    }
    if (uploadedCount > 0) {
      await fetchApplications();
    }
  };

  // documents[] metadata for save/submit payloads. Slots whose only file was
  // removed hold an empty array — reading files[0].name would crash the save.
  const buildDocumentsPayload = () =>
    Object.entries(dynamicFileData)
      .filter(([, files]) => files.length > 0)
      .map(([docType, files]) => {
        const file = files[0];
        return {
          document_id: docType,
          document_type: docType,
          file_path: file.name,
          original_filename: file.name,
          upload_time: new Date().toISOString(),
        };
      });

  // The application a save/submit may target: the draft being edited — but
  // only while the dropdown still matches its scholarship, otherwise saving
  // would overwrite draft A with scholarship B's data (the backend update
  // keeps the original scholarship_type) — or the draft created earlier in
  // this session.
  const resolveTargetApplicationId = (): number | null => {
    const editingMatchesSelection =
      editingApplication?.scholarship_type === selectedScholarship?.code;
    return (
      (editingMatchesSelection ? editingApplication?.id : null) ??
      savedApplicationIdRef.current
    );
  };

  const handleSaveDraft = async () => {
    if (!selectedScholarship) return;

    // When the scholarship defines real sub-types, never fall back to the
    // synthetic "general" category (it matches no quota slot at distribution);
    // send [] so the backend guard / draft stays honest.
    const hasRealEligibleSubTypes = realSubTypes.length > 0;

    setSubmitting(true);
    try {
      // Include the applicant's postal account (郵局帳號) so the admin review
      // dialog and the bank-verification service can see what the student
      // entered — it lives in a dedicated wizard section, not dynamicFormData.
      const formFields = buildApplicationFormFields(
        dynamicFormData,
        accountNumber
      );

      const applicationData: ApplicationCreate = {
        scholarship_type: selectedScholarship.code,
        configuration_id: selectedScholarship.configuration_id || 0,
        scholarship_subtype_list:
          selectedSubTypes.length > 0
            ? selectedSubTypes
            : hasRealEligibleSubTypes
              ? []
              : ["general"],
        agree_terms: agreedToTerms,
        sub_type_preferences:
          subTypePreferences.length > 0 ? subTypePreferences : undefined,
        form_data: {
          fields: formFields,
          documents: buildDocumentsPayload(),
        },
      };

      // A draft created earlier in this session (savedApplicationIdRef) must be
      // updated, not re-created — the create path used to run again on every
      // save click, duplicating the application and all of its files.
      const existingApplicationId = resolveTargetApplicationId();

      if (existingApplicationId) {
        // Update existing draft
        await updateApplication(existingApplicationId, applicationData);
        await uploadPendingDocuments(existingApplicationId);
        toast.success(text.draftSaved);
      } else {
        // Create new draft
        const application = await createApplication(applicationData, true);

        if (application && application.id) {
          savedApplicationIdRef.current = application.id;
          await uploadPendingDocuments(application.id);
          toast.success(text.draftSaved);
        }
      }
    } catch (error: unknown) {
      toast.error(text.submitError + ": " + (error instanceof Error ? error.message : String(error)));
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = async () => {
    if (!selectedScholarship) return;

    // Enforce the Taiwan mobile format for 聯絡電話 before submitting. The field
    // is required across every application form; the backend rejects the same
    // value too, but blocking here gives the student immediate feedback.
    const contactPhone = dynamicFormData["contact_phone"];
    if (
      contactPhone != null &&
      String(contactPhone) !== "" &&
      !isValidTaiwanMobile(contactPhone)
    ) {
      toast.error(TAIWAN_MOBILE_MESSAGE);
      return;
    }

    // When the scholarship defines real sub-types, never fall back to the
    // synthetic "general" category (it matches no quota slot at distribution);
    // send [] so the backend guard / draft stays honest.
    const hasRealEligibleSubTypes = realSubTypes.length > 0;

    setSubmitting(true);
    try {
      // Include the applicant's postal account (郵局帳號) so the admin review
      // dialog and the bank-verification service can see what the student
      // entered — it lives in a dedicated wizard section, not dynamicFormData.
      const formFields = buildApplicationFormFields(
        dynamicFormData,
        accountNumber
      );

      const applicationData: ApplicationCreate = {
        scholarship_type: selectedScholarship.code,
        configuration_id: selectedScholarship.configuration_id || 0,
        scholarship_subtype_list:
          selectedSubTypes.length > 0
            ? selectedSubTypes
            : hasRealEligibleSubTypes
              ? []
              : ["general"],
        agree_terms: agreedToTerms,
        sub_type_preferences:
          subTypePreferences.length > 0 ? subTypePreferences : undefined,
        form_data: {
          fields: formFields,
          documents: buildDocumentsPayload(),
        },
      };

      let applicationId: number;

      // Same session-draft reuse as handleSaveDraft: submitting right after
      // 儲存草稿 must target the draft we already created, not make a new one.
      const existingApplicationId = resolveTargetApplicationId();

      if (existingApplicationId) {
        // Update existing draft
        await updateApplication(existingApplicationId, applicationData);
        applicationId = existingApplicationId;
      } else {
        // Create new application
        const application = await createApplication(applicationData, true);

        if (!application || !application.id) {
          throw new Error("Failed to create application");
        }
        applicationId = application.id;
        savedApplicationIdRef.current = application.id;
      }

      await uploadPendingDocuments(applicationId);

      // Submit application
      await submitApplicationApi(applicationId);

      // The submitted application must never be targeted by a later
      // save/submit in this session — a fresh application starts clean.
      savedApplicationIdRef.current = null;

      toast.success(text.submitSuccess);
      onComplete();
    } catch (error: unknown) {
      toast.error(text.submitError + ": " + (error instanceof Error ? error.message : String(error)));
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <Card>
        <CardContent className="p-12 text-center">
          <Loader2 className="h-12 w-12 animate-spin mx-auto mb-4 text-nycu-blue-600" />
          <p className="text-lg text-gray-600">{text.loading}</p>
        </CardContent>
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <CardContent className="p-12 text-center">
          <AlertCircle className="h-12 w-12 mx-auto mb-4 text-red-500" />
          <p className="text-lg text-red-600 mb-4">{text.loadError}</p>
          <p className="text-sm text-gray-600">{error}</p>
        </CardContent>
      </Card>
    );
  }

  const eligibleSubTypes = realSubTypes;
  const selectionMode =
    selectedScholarship?.sub_type_selection_mode ?? "multiple";
  const hasSpecialSubTypes = realSubTypes.length > 0;

  const applicationDocumentNote =
    locale === "zh"
      ? selectedScholarship?.application_document_note
      : selectedScholarship?.application_document_note_en ||
        selectedScholarship?.application_document_note;

  return (
    <div className="space-y-6">
      {/* Personal Information Section */}
      {/* scroll-mt clears the sticky site header when 前往個人資料 scrolls here */}
      <Card ref={personalInfoSectionRef} className="scroll-mt-24">
        <CardHeader>
          <div className="flex items-center gap-3">
            <div className="p-3 bg-violet-100 rounded-lg">
              <User className="h-6 w-6 text-violet-600" />
            </div>
            <div>
              <CardTitle className="text-xl font-bold">
                {text.personalInfoSectionTitle}
              </CardTitle>
              <CardDescription className="mt-1">
                {text.personalInfoSectionDescription}
              </CardDescription>
            </div>
            {personalInfoSaved && (
              <Badge className="ml-auto bg-green-100 text-green-700 border-green-200">
                <CheckCircle className="h-3 w-3 mr-1" />
                {text.saved}
              </Badge>
            )}
          </div>
        </CardHeader>
        <CardContent className="space-y-6">
          {/* Advisor Information */}
          <div>
            <h3 className="text-base font-semibold mb-3 flex items-center gap-2">
              <User className="h-4 w-4 text-violet-600" />
              {text.advisorInfo}
            </h3>
            {advisorNotes.length > 0 && (
              <ul className="mb-3 list-decimal list-inside space-y-1 text-sm text-gray-600">
                {advisorNotes.map((note, i) => (
                  <li key={i}>{note}</li>
                ))}
              </ul>
            )}
            {advisorErrors.length > 0 && (
              <Alert variant="destructive" className="mb-3">
                <AlertCircle className="h-4 w-4" />
                <AlertDescription>
                  {advisorErrors.map((e, i) => (
                    <div key={i}>{e}</div>
                  ))}
                </AlertDescription>
              </Alert>
            )}
            <div className="grid md:grid-cols-2 gap-4">
              <div className="space-y-2">
                <Label htmlFor="advisor_name">
                  {fixedText.fields.advisor_name.label}{" "}
                  <span className="text-red-500">*</span>
                </Label>
                <Input
                  id="advisor_name"
                  placeholder={fixedText.fields.advisor_name.placeholder}
                  value={advisorName}
                  onChange={e => {
                    setAdvisorName(e.target.value);
                    setIsPersonalInfoDirty(true);
                    if (advisorErrors.length > 0) setAdvisorErrors([]);
                  }}
                />
              </div>
              <div className="space-y-2">
                <Label htmlFor="advisor_email">
                  {fixedText.fields.advisor_email.label}{" "}
                  <span className="text-red-500">*</span>
                </Label>
                <Input
                  id="advisor_email"
                  type="email"
                  placeholder={fixedText.fields.advisor_email.placeholder}
                  value={advisorEmail}
                  onChange={e => handleAdvisorEmailChange(e.target.value)}
                  className={emailValidationError ? "border-red-500" : ""}
                />
                {emailValidationError && (
                  <div className="text-sm text-red-600 flex items-center gap-2">
                    <AlertCircle className="w-4 h-4" />
                    {emailValidationError}
                  </div>
                )}
                <FixedItemHelpText text={fixedText.fields.advisor_email.helpText} />
              </div>
              <div className="space-y-2 md:col-span-2">
                <Label htmlFor="advisor_nycu_id">
                  {fixedText.fields.advisor_nycu_id.label}{" "}
                  <span className="text-red-500">*</span>
                </Label>
                <Input
                  id="advisor_nycu_id"
                  placeholder={fixedText.fields.advisor_nycu_id.placeholder}
                  value={advisorNycuId}
                  onChange={e => {
                    setAdvisorNycuId(uppercaseInputValue(e.target));
                    setIsPersonalInfoDirty(true);
                    if (advisorErrors.length > 0) setAdvisorErrors([]);
                  }}
                />
                <FixedItemHelpText
                  text={fixedText.fields.advisor_nycu_id.helpText}
                />
              </div>
            </div>
          </div>

          {/* Bank Information */}
          <div>
            <h3 className="text-base font-semibold mb-3 flex items-center gap-2">
              <CreditCard className="h-4 w-4 text-green-600" />
              {text.bankInfo}
            </h3>
            {bankErrors.length > 0 && (
              <Alert variant="destructive" className="mb-3">
                <AlertCircle className="h-4 w-4" />
                <AlertDescription>
                  {bankErrors.map((e, i) => (
                    <div key={i}>{e}</div>
                  ))}
                </AlertDescription>
              </Alert>
            )}
            <div className="space-y-4">
              <div className="space-y-2">
                <Label htmlFor="account_number">
                  {fixedText.fields.postal_account.label}{" "}
                  <span className="text-red-500">*</span>
                </Label>
                <Input
                  id="account_number"
                  placeholder={fixedText.fields.postal_account.placeholder}
                  value={accountNumber}
                  onChange={e => {
                    setAccountNumber(e.target.value);
                    setIsPersonalInfoDirty(true);
                    if (bankErrors.length > 0) setBankErrors([]);
                  }}
                />
                <FixedItemHelpText
                  text={fixedText.fields.postal_account.helpText}
                />
              </div>
              <div className="space-y-2">
                <Label>
                  {fixedText.bankDocument.label}
                  {isBankDocumentRequired && (
                    <>
                      {" "}
                      <span className="text-red-500">*</span>
                    </>
                  )}
                </Label>
                {existingBankDocument && (
                  <div className="p-3 border rounded-lg bg-green-50 border-green-200">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <CheckCircle className="w-5 h-5 text-green-600" />
                        <span className="text-sm font-medium text-green-800">
                          {text.documentUploaded}
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={handlePreviewBankDocument}
                        >
                          <Eye className="w-4 h-4 mr-1" />
                          {text.preview}
                        </Button>
                        <Button
                          variant="destructive"
                          size="sm"
                          onClick={handleDeleteBankDocument}
                        >
                          <X className="w-4 h-4 mr-1" />
                          {text.deleteBankDoc}
                        </Button>
                      </div>
                    </div>
                  </div>
                )}
                <FileUpload
                  onFilesChange={files => {
                    setBankDocumentFiles(files);
                    setIsPersonalInfoDirty(true);
                  }}
                  acceptedTypes={[".jpg", ".jpeg", ".png", ".pdf"]}
                  maxSize={10 * 1024 * 1024}
                  maxFiles={1}
                  initialFiles={bankDocumentFiles}
                  fileType="bank_document"
                  locale={locale}
                />
                <FixedItemHelpText
                  text={fixedText.bankDocument.description}
                  className="text-xs"
                />
              </div>
            </div>
          </div>

          {/* Save Personal Info Button */}
          <div className="flex justify-end">
            <Button
              onClick={handleSavePersonalInfo}
              disabled={savingPersonalInfo || personalInfoSaved}
              variant={personalInfoSaved ? "outline" : "default"}
              className={personalInfoSaved ? "" : "nycu-gradient text-white"}
            >
              {savingPersonalInfo ? (
                <>
                  <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                  {text.saving}
                </>
              ) : personalInfoSaved ? (
                <>
                  <CheckCircle className="h-4 w-4 mr-2" />
                  {text.saved}
                </>
              ) : (
                <>
                  <Save className="h-4 w-4 mr-2" />
                  {text.savePersonalInfo}
                </>
              )}
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Scholarship Application Section */}
      <Card>
        <CardHeader>
          <div className="flex items-center gap-3">
            <div className="p-3 bg-amber-100 rounded-lg">
              <Award className="h-6 w-6 text-amber-600" />
            </div>
            <div>
              <CardTitle className="text-2xl">
                {text.applyForScholarship}
              </CardTitle>
              <CardDescription>
                {text.applyForScholarshipDescription}
              </CardDescription>
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-6">
          {/* Scholarship Selection */}
          <div className="space-y-2">
            <Label htmlFor="scholarship_type">
              {text.selectScholarship} <span className="text-red-500">*</span>
            </Label>
            <Select
              value={
                selectedScholarship?.configuration_id != null
                  ? String(selectedScholarship.configuration_id)
                  : ""
              }
              onValueChange={handleScholarshipChange}
            >
              <SelectTrigger>
                <SelectValue placeholder={text.selectScholarshipPlaceholder} />
              </SelectTrigger>
              <SelectContent>
                {eligibleScholarships.map(scholarship => (
                  <SelectItem
                    key={scholarship.configuration_id}
                    value={String(scholarship.configuration_id)}
                  >
                    {locale === "zh"
                      ? scholarship.name
                      : scholarship.name_en || scholarship.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {editingSubTypeNotice && (
            <Alert className="border-amber-200 bg-amber-50">
              <AlertCircle className="h-4 w-4 text-amber-600" />
              <AlertDescription className="text-amber-800">
                {editingSubTypeNotice}
              </AlertDescription>
            </Alert>
          )}

          {/* Sub-type Selection */}
          {selectedScholarship && hasSpecialSubTypes && (
            <div className="space-y-2">
              <Label>
                <span className="font-semibold">1. {text.selectPrograms}</span>{" "}
                <span className="text-red-500">*</span>
              </Label>
              <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                {eligibleSubTypes.map((subType, index) => {
                  const subTypeValue = subType.value;
                  const isSelected = subTypeValue
                    ? selectedSubTypes.includes(subTypeValue)
                    : false;

                  const isSelectable = (() => {
                    if (!subTypeValue) return false;

                    if (selectionMode === "hierarchical") {
                      const expectedIndex = selectedSubTypes.length;
                      return isSelected || index === expectedIndex;
                    }

                    return true;
                  })();

                  return (
                    <Card
                      key={subType.value || subType.label}
                      className={clsx(
                        "relative cursor-pointer transition-all duration-200",
                        isSelectable && "hover:border-primary/50",
                        isSelected && "border-primary bg-primary/5",
                        !isSelectable &&
                          "opacity-50 cursor-not-allowed bg-gray-50"
                      )}
                      onClick={() => {
                        if (isSelectable && subTypeValue) {
                          handleSubTypeSelection(subTypeValue);
                        }
                      }}
                    >
                      <div className="absolute top-2 right-2 w-4 h-4 rounded-full border-2 flex items-center justify-center">
                        {isSelected && (
                          <div className="w-2 h-2 rounded-full bg-primary" />
                        )}
                      </div>
                      <CardContent className="p-4">
                        <p className="text-sm font-medium">
                          {locale === "zh" ? subType.label : subType.label_en}
                        </p>
                      </CardContent>
                    </Card>
                  );
                })}
              </div>

              {/* Selection mode description */}
              <div className="text-xs text-gray-600">
                {selectionMode === "single"
                  ? text.singleSelection
                  : selectionMode === "hierarchical"
                    ? text.hierarchicalSelection
                    : text.multipleSelection}
              </div>

              {hasSpecialSubTypes && selectedSubTypes.length === 0 && (
                <p className="text-sm text-destructive">
                  {text.programsRequired}
                </p>
              )}

              {/* Sub-type preference ordering (temporarily hidden — see
                  SHOW_PREFERENCE_ORDERING) */}
              {SHOW_PREFERENCE_ORDERING && selectedSubTypes.length >= 2 && (
                <div className="mt-4">
                  <h4 className="text-sm font-semibold mb-2">
                    <span>2. </span>
                    <span className="text-red-600">
                      {text.preferenceOrderInstruction}
                    </span>
                  </h4>
                  <div className="space-y-2">
                    {subTypePreferences.map((subType, index) => {
                      const config = eligibleSubTypes.find(
                        c => c.value === subType
                      );
                      return (
                        <div
                          key={subType}
                          className="flex items-center gap-2 p-2 bg-gray-50 rounded"
                        >
                          <div className="flex flex-col">
                            <button
                              type="button"
                              disabled={index === 0}
                              onClick={() => handleMovePreference(index, "up")}
                              className="p-0.5 text-gray-500 hover:text-gray-700 disabled:opacity-30"
                            >
                              ▲
                            </button>
                            <button
                              type="button"
                              disabled={index === subTypePreferences.length - 1}
                              onClick={() =>
                                handleMovePreference(index, "down")
                              }
                              className="p-0.5 text-gray-500 hover:text-gray-700 disabled:opacity-30"
                            >
                              ▼
                            </button>
                          </div>
                          <span className="text-sm font-medium w-6">
                            {index + 1}.
                          </span>
                          <span className="flex-1 text-sm">
                            {locale === "zh"
                              ? config?.label || subType
                              : config?.label_en || config?.label || subType}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* Dynamic Application Form */}
          {selectedScholarship && (
            <DynamicApplicationForm
              scholarshipType={selectedScholarship.code}
              locale={locale}
              onFieldChange={(fieldName, value) => {
                setDynamicFormData(prev => ({
                  ...prev,
                  [fieldName]: value,
                }));
              }}
              onFileChange={(documentType, files) => {
                setDynamicFileData(prev => ({
                  ...prev,
                  [documentType]: files,
                }));
              }}
              initialValues={dynamicFormData}
              initialFiles={dynamicFileData}
              selectedSubTypes={selectedSubTypes}
            />
          )}

          {/* Admin-configured document note (獎學金管理設定 → 文件設定) */}
          {selectedScholarship && applicationDocumentNote && (
            <p className="text-sm text-gray-600 whitespace-pre-line">
              {applicationDocumentNote}
            </p>
          )}

          {/* Progress indicator */}
          {selectedScholarship && (
            <div className="space-y-2">
              <div className="flex justify-between text-sm">
                <span className="font-medium">{text.formProgress}</span>
                <span className="font-semibold text-nycu-blue-700">
                  {formProgress}%
                </span>
              </div>
              <Progress value={formProgress} className="h-2" />
              {formProgress < 100 && personalInfoSaved && (
                <p className="text-sm text-amber-600">
                  {text.completeAllRequired} ({formProgress}%)
                </p>
              )}
              {!personalInfoSaved && (
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-amber-600">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>{text.savePersonalInfoFirst}</span>
                  <Button
                    type="button"
                    variant="link"
                    size="sm"
                    className="h-auto p-0 text-nycu-blue-700"
                    onClick={() =>
                      personalInfoSectionRef.current?.scrollIntoView({
                        behavior: "smooth",
                        block: "start",
                      })
                    }
                  >
                    {text.goToPersonalInfo}
                  </Button>
                </div>
              )}
            </div>
          )}

          {/* Application Terms Agreement */}
          {selectedScholarship && selectedScholarship.terms_document_url && (
            <div className="space-y-3">
              <Alert className="border-blue-200 bg-blue-50">
                <FileText className="h-5 w-5 text-blue-600" />
                <AlertDescription>
                  <div className="flex items-center justify-between">
                    <div className="flex-1">
                      <p className="font-medium text-blue-900 mb-1">
                        {text.termsAvailable}
                      </p>
                      <p className="text-sm text-blue-700">
                        {text.mustAgreeTerms}
                      </p>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={handlePreviewTerms}
                      className="ml-4 border-blue-300 text-blue-700 hover:bg-blue-100"
                    >
                      <Eye className="h-4 w-4 mr-2" />
                      {text.viewTerms}
                    </Button>
                  </div>
                </AlertDescription>
              </Alert>

              <div className="flex items-center space-x-3 p-4 bg-gray-50 rounded-lg border-2 border-gray-200">
                <Checkbox
                  id="agree-terms"
                  checked={agreedToTerms}
                  onCheckedChange={checked =>
                    setAgreedToTerms(checked === true)
                  }
                  className="h-5 w-5"
                />
                <Label
                  htmlFor="agree-terms"
                  className="text-base font-medium leading-relaxed cursor-pointer flex-1"
                >
                  {text.agreeTerms}
                </Label>
              </div>
            </div>
          )}

          {/* Action buttons */}
          <div className="flex justify-between pt-4">
            <Button variant="outline" onClick={onBack} size="lg">
              <ChevronLeft className="h-5 w-5 mr-2" />
              {text.backButton}
            </Button>
            <div className="flex gap-3">
              <Button
                variant="outline"
                onClick={handleSaveDraft}
                disabled={submitting || !selectedScholarship}
                size="lg"
              >
                {submitting ? (
                  <>
                    <Loader2 className="h-5 w-5 mr-2 animate-spin" />
                    {text.saving}
                  </>
                ) : (
                  <>
                    <Save className="h-5 w-5 mr-2" />
                    {text.saveDraft}
                  </>
                )}
              </Button>
              <Button
                onClick={() => setShowSubmitPreview(true)}
                disabled={
                  submitting ||
                  !personalInfoSaved ||
                  formProgress < 100 ||
                  Boolean(
                    selectedScholarship?.terms_document_url && !agreedToTerms
                  )
                }
                size="lg"
                className="nycu-gradient text-white px-8"
              >
                {submitting ? (
                  <>
                    <Loader2 className="h-5 w-5 mr-2 animate-spin" />
                    {text.submitting}
                  </>
                ) : (
                  <>
                    <Send className="h-5 w-5 mr-2" />
                    {text.submitApplication}
                  </>
                )}
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Terms Preview Dialog */}
      <FilePreviewDialog
        isOpen={showTermsPreview}
        onClose={handleCloseTermsPreview}
        file={termsPreviewFile}
        locale={locale}
      />

      {/* Bank Document Preview Dialog */}
      <FilePreviewDialog
        isOpen={showBankDocPreview}
        onClose={() => setShowBankDocPreview(false)}
        file={bankDocPreviewFile}
        locale={locale}
      />

      {/* Submit Preview Dialog */}
      <Dialog open={showSubmitPreview} onOpenChange={setShowSubmitPreview}>
        <DialogContent className="max-w-2xl max-h-[80vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="text-xl flex items-center gap-2">
              <Eye className="h-5 w-5" />
              {text.submitPreview.title}
            </DialogTitle>
            <DialogDescription>
              {text.submitPreview.description}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            {/* Student Info */}
            {userInfo && (
              <div>
                <h3 className="text-sm font-semibold text-gray-500 mb-2">
                  {text.submitPreview.studentInfo}
                </h3>
                <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm bg-gray-50 rounded-lg p-4">
                  <div>
                    <span className="text-gray-500">
                      {text.submitPreview.name}
                    </span>
                    <p className="font-medium">{userInfo.name || "-"}</p>
                  </div>
                  <div>
                    <span className="text-gray-500">
                      {text.submitPreview.studentId}
                    </span>
                    <p className="font-medium">{userInfo.nycu_id || "-"}</p>
                  </div>
                  <div>
                    <span className="text-gray-500">
                      {text.submitPreview.department}
                    </span>
                    <p className="font-medium">{userInfo.dept_name || "-"}</p>
                  </div>
                  {studentInfo && (
                    <>
                      <div>
                        <span className="text-gray-500">
                          {text.submitPreview.degree}
                        </span>
                        <p className="font-medium">
                          {(() => {
                            const degreeCodeToZh: Record<string, string> = {
                              "1": "博士",
                              "2": "碩士",
                              "3": "學士",
                            };
                            const val = String(studentInfo.std_degree || "");
                            const zhKey = degreeCodeToZh[val];
                            if (zhKey) {
                              return text.degreeShort[zhKey] || zhKey;
                            }
                            return val || "-";
                          })()}
                        </p>
                      </div>
                      <div>
                        <span className="text-gray-500">
                          {text.submitPreview.enrollment}
                        </span>
                        <p className="font-medium">
                          {studentInfo.std_enrollyear
                            ? locale === "zh"
                              ? `${studentInfo.std_enrollyear} 學年度第 ${studentInfo.std_enrollterm || "?"} 學期`
                              : `Year ${studentInfo.std_enrollyear}, Semester ${studentInfo.std_enrollterm || "?"}`
                            : "-"}
                        </p>
                      </div>
                    </>
                  )}
                </div>
              </div>
            )}

            <Separator />

            {/* Personal Info */}
            <div>
              <h3 className="text-sm font-semibold text-gray-500 mb-2">
                {text.submitPreview.personalInfo}
              </h3>
              <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm bg-gray-50 rounded-lg p-4">
                <div>
                  <span className="text-gray-500">
                    {fixedText.fields.advisor_name.label}
                  </span>
                  <p className="font-medium">{advisorName || "-"}</p>
                </div>
                <div>
                  <span className="text-gray-500">
                    {fixedText.fields.advisor_email.label}
                  </span>
                  <p className="font-medium">{advisorEmail || "-"}</p>
                </div>
                <div>
                  <span className="text-gray-500">
                    {fixedText.fields.advisor_nycu_id.label}
                  </span>
                  <p className="font-medium">{advisorNycuId || "-"}</p>
                </div>
                <div className="col-span-2">
                  <span className="text-gray-500">
                    {fixedText.fields.postal_account.label}
                  </span>
                  <p className="font-medium">{accountNumber || "-"}</p>
                </div>
              </div>
            </div>

            <Separator />

            {/* Uploaded Documents */}
            <div>
              <h3 className="text-sm font-semibold text-gray-500 mb-2">
                {text.submitPreview.uploadedDocuments}
              </h3>
              <div className="space-y-2 text-sm bg-gray-50 rounded-lg p-4">
                {/* Passbook */}
                <div className="flex items-center justify-between">
                  <span className="text-gray-500">
                    {fixedText.bankDocument.label}
                  </span>
                  <div className="flex items-center gap-2">
                    {existingBankDocument ? (
                      <>
                        <CheckCircle className="h-4 w-4 text-green-600" />
                        <span className="text-green-700 font-medium">
                          {text.submitPreview.uploaded}
                        </span>
                        <Button
                          variant="ghost"
                          size="sm"
                          onClick={handlePreviewBankDocument}
                          className="h-6 px-2 text-nycu-blue-600"
                        >
                          <Eye className="h-3 w-3 mr-1" />
                          {text.submitPreview.previewBtn}
                        </Button>
                      </>
                    ) : bankDocumentFiles.length > 0 ? (
                      <>
                        <CheckCircle className="h-4 w-4 text-green-600" />
                        <span className="text-green-700 font-medium">
                          {locale === "zh"
                            ? `${text.submitPreview.pending}：${bankDocumentFiles[0].name}`
                            : `${text.submitPreview.pending}: ${bankDocumentFiles[0].name}`}
                        </span>
                      </>
                    ) : (
                      <>
                        <AlertCircle className="h-4 w-4 text-amber-500" />
                        <span className="text-amber-700">
                          {text.submitPreview.notUploaded}
                        </span>
                      </>
                    )}
                  </div>
                </div>

              </div>
            </div>

            <Separator />

            {/* Scholarship Info */}
            <div>
              <h3 className="text-sm font-semibold text-gray-500 mb-2">
                {text.submitPreview.scholarshipApplication}
              </h3>
              <div className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm bg-gray-50 rounded-lg p-4">
                <div className="col-span-2">
                  <span className="text-gray-500">
                    {text.submitPreview.scholarship}
                  </span>
                  <p className="font-medium">
                    {selectedScholarship
                      ? locale === "zh"
                        ? selectedScholarship.name
                        : selectedScholarship.name_en ||
                          selectedScholarship.name
                      : "-"}
                  </p>
                </div>
                {hasSpecialSubTypes && selectedSubTypes.length > 0 && (
                  <>
                    <div className="col-span-2">
                      <span className="text-gray-500">
                        {text.submitPreview.programs}
                      </span>
                      <div className="flex flex-wrap gap-1 mt-1">
                        {selectedSubTypes.map(st => {
                          const config = eligibleSubTypes.find(
                            c => c.value === st
                          );
                          return (
                            <Badge key={st} variant="secondary">
                              {locale === "zh"
                                ? config?.label || st
                                : config?.label_en || config?.label || st}
                            </Badge>
                          );
                        })}
                      </div>
                    </div>
                    {SHOW_PREFERENCE_ORDERING &&
                      subTypePreferences.length >= 2 && (
                      <div className="col-span-2">
                        <span className="text-gray-500">
                          {text.submitPreview.preferenceOrder}
                        </span>
                        <div className="mt-1 space-y-1">
                          {subTypePreferences.map((st, i) => {
                            const config = eligibleSubTypes.find(
                              c => c.value === st
                            );
                            return (
                              <div key={st} className="flex items-center gap-2">
                                <span className="text-sm font-semibold text-nycu-blue-700 w-6">
                                  {i + 1}.
                                </span>
                                <span className="text-sm font-medium">
                                  {locale === "zh"
                                    ? config?.label || st
                                    : config?.label_en || config?.label || st}
                                </span>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          </div>

          {/* Warning */}
          <Alert className="border-amber-200 bg-amber-50">
            <AlertCircle className="h-4 w-4 text-amber-600" />
            <AlertDescription className="text-amber-800 font-medium">
              {text.submitPreview.warning}
            </AlertDescription>
          </Alert>

          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => setShowSubmitPreview(false)}
            >
              {text.submitPreview.goBack}
            </Button>
            <Button
              onClick={() => {
                setShowSubmitPreview(false);
                handleSubmit();
              }}
              disabled={submitting}
              className="nycu-gradient text-white"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                  {text.submitting}
                </>
              ) : (
                <>
                  <Send className="h-4 w-4 mr-2" />
                  {text.submitPreview.confirmSubmit}
                </>
              )}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
