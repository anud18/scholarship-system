import { collectUploadFailures, uploadErrorWithFileName } from "../upload-error";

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

describe("collectUploadFailures", () => {
  it("treats a fulfilled success:false response as a failure", () => {
    // API calls resolve (not reject) on HTTP 400 — counting every fulfilled
    // promise as success showed 上傳成功 for files the backend refused.
    const failures = collectUploadFailures(
      ["ok.pdf", "locked.pdf", "broken.jpg"],
      [
        { status: "fulfilled", value: { success: true } },
        {
          status: "fulfilled",
          value: { success: false, message: "PDF 有設定開啟密碼，請移除密碼後再上傳" },
        },
        { status: "rejected", reason: new Error("網路錯誤") },
      ]
    );

    expect(failures).toEqual([
      { index: 1, message: "locked.pdf：PDF 有設定開啟密碼，請移除密碼後再上傳" },
      { index: 2, message: "broken.jpg：網路錯誤" },
    ]);
  });

  it("returns nothing when every upload succeeded", () => {
    expect(
      collectUploadFailures(["a.pdf"], [{ status: "fulfilled", value: { success: true } }])
    ).toEqual([]);
  });
});
