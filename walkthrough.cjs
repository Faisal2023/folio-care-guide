const { chromium } = require("playwright");
const fs = require("fs"),
  assert = require("assert"),
  { execFileSync } = require("child_process");
async function main() {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
  });
  const size = { width: 1440, height: 1000 };
  const context = await browser.newContext({
    viewport: size,
    recordVideo: { dir: "recordings", size },
  });
  const page = await context.newPage(),
    video = page.video();
  const pause = (n = 2200) => page.waitForTimeout(n);
  const caption = async (text) => {
    console.log(text);
    await page.evaluate((text) => {
      let label = document.querySelector("#caption");
      if (!label) {
        label = document.createElement("div");
        label.id = "caption";
        Object.assign(label.style, {
          position: "fixed",
          bottom: "14px",
          left: "50%",
          transform: "translateX(-50%)",
          background: "#171b37",
          borderRadius: "12px",
          padding: "15px 24px",
          color: "white",
          font: "500 19px Arial",
          whiteSpace: "nowrap",
          pointerEvents: "none",
          zIndex: 100,
        });
        document.body.appendChild(label);
      }
      label.textContent = text;
    }, text);
  };
  const click = (text) =>
    text.includes(".")
      ? page.locator(".entry").filter({ hasText: text }).first().click()
      : page.getByText(text, { exact: true }).first().click();
  const back = () =>
    page.getByRole("button", { name: "Documents", exact: true }).click();
  page.setDefaultTimeout(15000);
  page.on("pageerror", (e) => console.error(e));
  try {
    await page.goto(process.env.BASE_URL || "http://127.0.0.1:8091");
    await page
      .getByLabel("Access key")
      .fill(
        process.env.FOLIO_KEY ||
          fs.readFileSync(".env", "utf8").trim().split("=")[1],
      );
    await click("Continue");
    await page.getByText("Your workspace is empty").waitFor();
    await caption(
      "01    Upload a batch of invoices, scans and spreadsheet records.",
    );
    await pause();
    await page
      .locator("input[type=file]")
      .first()
      .setInputFiles(
        [
          "Receipt.jpg",
          "Scan.pdf",
          "Damaged.pdf",
          "Cafe.pdf",
          "Orders.csv",
          "Ledger.xlsx",
          "Northwind.pdf",
        ].map((n) => "samples/" + n),
      );
    await pause(1300);
    await caption(
      "02    A background worker reads text, runs OCR and checks financial totals.",
    );
    await page
      .locator(".entry")
      .filter({ hasText: "Northwind.pdf" })
      .filter({ hasText: "Needs review" })
      .waitFor({ timeout: 60000 });
    await pause(2500);
    await page.screenshot({ path: "/tmp/folio.png" });
    await click("Northwind.pdf");
    await caption(
      "03    The supplier and invoice number also appear in the Excel ledger.",
    );
    await pause(3200);
    await click("Compare with…");
    await pause(1100);
    await click("Ledger.xlsx");
    await page.getByLabel("Go to record").fill("2");
    await page.getByLabel("Go to record").press("Enter");
    await page.getByText("Subtotal + tax differs from total").waitFor();
    await caption(
      "04    The April sheet reports 135.00, but subtotal plus tax gives 132.00.",
    );
    await pause(3400);
    await click("Compare records");
    await page.getByText("Different", { exact: true }).waitFor();
    await caption(
      "05    Cross-verification isolates the conflicting total, field by field.",
    );
    await pause(3500);
    await click("Compare entire files");
    await page.getByText("total different").waitFor();
    await caption(
      "File reconciliation checks every supplier and invoice number, including unpaired records.",
    );
    await pause(2800);
    await click("Close comparison");
    await click("Clear");
    await back();
    await click("Cafe.pdf");
    await caption(
      "06    The extractor left an uncertain customer blank. Check the source before saving.",
    );
    await pause(3200);
    await page
      .getByLabel("Customer name")
      .pressSequentially("Bright Co", { delay: 130 });
    await pause(1300);
    await click("Save & revalidate");
    await page.getByText("Revision 2").waitFor();
    await caption(
      "07    The correction creates a new revision and validation runs again.",
    );
    await pause(2700);
    await back();
    await click("Semantic");
    await page
      .getByLabel("Search documents")
      .pressSequentially("coffee purchase", { delay: 110 });
    await page
      .locator(".entry")
      .first()
      .filter({ hasText: "Cafe.pdf" })
      .waitFor();
    await caption(
      "08    Semantic search ranks receipts by meaning using local embeddings.",
    );
    await pause(3200);
    await page.getByLabel("Search documents").fill("");
    await click("Keyword");
    await click("Damaged.pdf");
    await caption(
      "09    A damaged PDF fails independently. Retry transient failures or upload a repaired file.",
    );
    await pause(2900);
    await click("Retry processing");
    await page
      .locator(".entry")
      .filter({ hasText: "Damaged.pdf" })
      .filter({ hasText: "Failed" })
      .waitFor();
    await pause(2000);
    assert.equal(await page.locator(".entry").count(), 7);
  } finally {
    await context.close();
    await browser.close();
  }
  execFileSync("ffmpeg", [
    "-y",
    "-loglevel",
    "error",
    "-i",
    await video.path(),
    "-vcodec",
    "libx264",
    "-threads",
    "3",
    "-pix_fmt",
    "yuv420p",
    "-movflags",
    "+faststart",
    "walkthrough.mp4",
  ]);
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
