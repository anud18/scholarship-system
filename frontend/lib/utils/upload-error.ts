/**
 * Prefix an upload failure with the file's name. The backend reason (e.g.
 * 「PDF 有設定開啟密碼，請移除密碼後再上傳」) alone doesn't tell a student
 * which of several attachments to replace.
 */
export function uploadErrorWithFileName(fileName: string, error: unknown): Error {
  const reason = error instanceof Error ? error.message : String(error);
  return new Error(`${fileName}：${reason}`);
}
