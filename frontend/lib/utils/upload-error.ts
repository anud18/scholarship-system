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

/**
 * Per-file failure messages for a batch of parallel uploads. API calls
 * resolve with `success: false` on HTTP errors instead of rejecting, so a
 * fulfilled promise is not by itself a successful upload.
 */
export function collectUploadFailures(
  fileNames: string[],
  results: PromiseSettledResult<UploadResult>[]
): string[] {
  return results.flatMap((result, index) => {
    if (result.status === "rejected") {
      return [uploadErrorWithFileName(fileNames[index], result.reason).message];
    }
    if (!result.value.success) {
      return [uploadErrorWithFileName(fileNames[index], result.value.message ?? "").message];
    }
    return [];
  });
}
