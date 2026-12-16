/**
 * Prefix an upload failure with the file's name. The backend reason (e.g.
 * 「PDF 有設定開啟密碼，請移除密碼後再上傳」) alone doesn't tell a student
 * which of several attachments to replace.
 */
export function uploadErrorWithFileName(fileName: string, error: unknown): Error {
  const reason = error instanceof Error ? error.message : String(error);
  return new Error(`${fileName}：${reason}`);
}

interface UploadResult {
  success: boolean;
  message?: string;
}

export interface UploadFailure {
  index: number;
  message: string;
}

/**
 * Per-file failures for a batch of parallel uploads, keyed by the file's
 * index. API calls resolve with `success: false` on HTTP errors instead of
 * rejecting, so a fulfilled promise is not by itself a successful upload.
 */
export function collectUploadFailures(
  fileNames: string[],
  results: PromiseSettledResult<UploadResult>[]
): UploadFailure[] {
  return results.flatMap((result, index) => {
    if (result.status === "rejected") {
      return [{ index, message: uploadErrorWithFileName(fileNames[index], result.reason).message }];
    }
    if (!result.value.success) {
      const reason = result.value.message ?? "";
      return [{ index, message: uploadErrorWithFileName(fileNames[index], reason).message }];
    }
    return [];
  });
}
