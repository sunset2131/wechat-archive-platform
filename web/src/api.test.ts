import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apiDownload,
  extractApiErrorDetail,
  parseContentDispositionFilename,
  sanitizeDownloadFilename,
  triggerBlobDownload,
} from "./api";

describe("api download, Content-Disposition parsing, CSRF and error handling", () => {
  beforeEach(() => {
    vi.stubGlobal("document", { cookie: "wa_csrf=tok-export-999" });
    vi.stubGlobal("window", {
      location: { pathname: "/channels/3" },
      dispatchEvent: vi.fn(),
      setTimeout: (...args: Parameters<typeof setTimeout>) => globalThis.setTimeout(...args),
      clearTimeout: (...args: Parameters<typeof clearTimeout>) => globalThis.clearTimeout(...args),
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it("parses RFC 5987 filename* before filename and sanitizes unsafe paths", () => {
    expect(
      parseContentDispositionFilename(
        `attachment; filename="fallback.zip"; filename*=UTF-8''%E5%AF%BC%E5%87%BA-%E5%8E%9F%E5%9B%BE.zip`,
      ),
    ).toBe("导出-原图.zip");
    expect(parseContentDispositionFilename('attachment; filename="archive-2026.csv"')).toBe(
      "archive-2026.csv",
    );
    expect(parseContentDispositionFilename("attachment; filename=plain.json")).toBe("plain.json");
    expect(parseContentDispositionFilename(null)).toBeNull();

    expect(sanitizeDownloadFilename("../../evil\\path/name?.zip", "safe.zip")).toBe("name_.zip");
    expect(sanitizeDownloadFilename("..", "safe.zip")).toBe("safe.zip");
    expect(sanitizeDownloadFilename("", "safe.csv")).toBe("safe.csv");
  });

  it("extracts FastAPI string and 422 validation array error details", () => {
    expect(extractApiErrorDetail({ detail: "Too many rows" }, "fallback")).toBe("Too many rows");
    expect(
      extractApiErrorDetail(
        {
          detail: [
            { loc: ["body", "start_time"], msg: "invalid offset" },
            { loc: ["body", "base_type"], msg: "must be >= 0" },
          ],
        },
        "fallback",
      ),
    ).toBe("start_time: invalid offset；base_type: must be >= 0");
  });

  it("downloads attachments with CSRF header, parses filename, and surfaces 413/409/422 JSON errors", async () => {
    const zipBytes = new Uint8Array([0x50, 0x4b, 0x03, 0x04]);
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(
        new Response(zipBytes, {
          status: 200,
          headers: {
            "Content-Type": "application/zip",
            "Content-Disposition": 'attachment; filename="channel-demo-with-images.zip"',
          },
        }),
      )
      .mockResolvedValueOnce(
        new Response("id,text\n1,hi\n", {
          status: 200,
          headers: { "Content-Type": "text/csv; charset=utf-8" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "Export exceeds row limit 10000" }), {
          status: 413,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({ detail: [{ loc: ["body", "conversation_ids"], msg: "max 100 items" }] }),
          {
            status: 422,
            headers: { "Content-Type": "application/json" },
          },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    const zipResult = await apiDownload(
      "/channels/3/exports/download",
      {
        method: "POST",
        body: JSON.stringify({ conversation_ids: [1], format: "html", include_images: true }),
      },
      "channel-demo-export.zip",
    );
    expect(zipResult.filename).toBe("channel-demo-with-images.zip");
    expect(zipResult.contentType).toBe("application/zip");
    expect(zipResult.blob.size).toBe(4);

    const [, init] = fetchMock.mock.calls[0];
    expect(init?.credentials).toBe("include");
    expect((init?.headers as Headers).get("X-CSRF-Token")).toBe("tok-export-999");
    expect((init?.headers as Headers).get("Content-Type")).toBe("application/json");

    // Without Content-Disposition, falls back deterministically.
    const csvResult = await apiDownload(
      "/channels/3/exports/download",
      { method: "POST", body: "{}" },
      "channel-demo-export.csv",
    );
    expect(csvResult.filename).toBe("channel-demo-export.csv");

    // 413 JSON error preserves status and detail.
    await expect(
      apiDownload("/channels/3/exports/download", { method: "POST", body: "{}" }),
    ).rejects.toMatchObject({
      status: 413,
      message: "Export exceeds row limit 10000",
    });

    // 422 Pydantic validation error parses field + msg.
    await expect(
      apiDownload("/channels/3/exports/download", { method: "POST", body: "{}" }),
    ).rejects.toMatchObject({
      status: 422,
      message: "conversation_ids: max 100 items",
    });
  });

  it("creates and reliably revokes blob object URLs when triggering browser download", () => {
    vi.useFakeTimers();
    const click = vi.fn();
    const remove = vi.fn();
    const link = {
      href: "",
      download: "",
      rel: "",
      style: { display: "" },
      click,
      remove,
    };
    const appendChild = vi.fn();
    vi.stubGlobal("document", {
      cookie: "",
      createElement: vi.fn(() => link),
      body: { appendChild },
    });
    const createObjectURL = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:mock-url-1");
    const revokeObjectURL = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});

    const blob = new Blob(["hello"], { type: "text/csv" });
    triggerBlobDownload(blob, "export.csv", 500);

    expect(createObjectURL).toHaveBeenCalledWith(blob);
    expect(appendChild).toHaveBeenCalledWith(link);
    expect(link.download).toBe("export.csv");
    expect(click).toHaveBeenCalledTimes(1);
    expect(remove).toHaveBeenCalledTimes(1);
    expect(revokeObjectURL).not.toHaveBeenCalled();

    vi.advanceTimersByTime(500);
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:mock-url-1");
  });
});
