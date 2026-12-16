import { uploadErrorWithFileName } from "../upload-error";

describe("uploadErrorWithFileName", () => {
  it("prefixes the backend reason with the rejected file's name", () => {
    const error = uploadErrorWithFileName(
      "投退保紀錄.pdf",
      new Error("PDF 有設定開啟密碼，請移除密碼後再上傳")
    );

    expect(error.message).toBe(
      "投退保紀錄.pdf：PDF 有設定開啟密碼，請移除密碼後再上傳"
    );
  });

  it("handles non-Error rejections", () => {
    expect(uploadErrorWithFileName("成績單.jpg", "network down").message).toBe(
      "成績單.jpg：network down"
    );
  });
});
