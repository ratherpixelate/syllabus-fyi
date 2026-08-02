import asyncio
import base64
import httpx
from pathlib import Path
from playwright.async_api import async_playwright

BASE_URL = "https://api.ktu.edu.in/ktu-web-portal-api/service/anon"
SCHEME_ID = 70
PDF_DIR = Path(__file__).parent / "downloads"


async def get_token_via_browser() -> str:
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox"]
        )
        page = await browser.new_page()

        await page.goto("https://ktu.edu.in/academics/scheme", timeout=90000, wait_until="domcontentloaded")
        await page.wait_for_selector("h3.clr-maroon", timeout=30000)

        async with page.expect_response(
            lambda r: "branchAccordingToScheme" in r.url,
            timeout=60000
        ) as response_info:
            scheme_row = page.locator(".border-bottom-dotted.row", has=page.locator("h3", has_text="B.TECH FULL TIME 2024 SCHEME"))
            branch_btn = scheme_row.locator("a", has_text="Branch")
            await branch_btn.click()
            await page.wait_for_url("**/academics/branch", timeout=30000)

        response = await response_info.value
        token = response.request.headers.get("x-token")
        await browser.close()
        return token


def make_headers(token: str) -> dict:
    return {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "X-Token": token,
        "Origin": "https://ktu.edu.in",
        "Referer": "https://ktu.edu.in/",
    }


async def fetch_branches(client: httpx.AsyncClient, token: str) -> list[dict]:
    branches = []
    page = 0
    while True:
        resp = await client.post(
            f"{BASE_URL}/branchAccordingToScheme",
            headers=make_headers(token),
            json={"number": page, "size": 50, "id": SCHEME_ID, "branchId": None},
        )
        resp.raise_for_status()
        data = resp.json()
        batch = data["content"]
        if not batch:
            break
        branches.extend(batch)
        page += 1
    return branches


async def fetch_syllabus_list(
    client: httpx.AsyncClient, token: str, curriculum_id: int
) -> list[dict]:
    resp = await client.post(
        f"{BASE_URL}/getSyllabus",
        headers=make_headers(token),
        json={"curriculumId": curriculum_id},
    )
    resp.raise_for_status()
    return resp.json()


async def download_pdf(
    client: httpx.AsyncClient, token: str, encrypt_id: str, out_path: Path
) -> None:
    if out_path.exists():
        print(f"  [skip] {out_path.name}")
        return

    resp = await client.post(
        f"{BASE_URL}/getAttachments",
        headers=make_headers(token),
        json={"encryptId": encrypt_id},
    )
    resp.raise_for_status()

    base64_string = resp.text.strip('"')
    pdf_bytes = base64.b64decode(base64_string)

    if not pdf_bytes.startswith(b"%PDF"):
        raise ValueError(f"Invalid PDF response for encryptId: {encrypt_id}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(pdf_bytes)
    print(f"  [saved] {out_path}")


async def main():
    print("Launching browser to acquire token...")
    token = await get_token_via_browser()
    print(f"Token acquired: {token[:20]}...")

    async with httpx.AsyncClient(timeout=60, http1=True, http2=False) as client:
        branches = await fetch_branches(client, token)
        print(f"Fetched {len(branches)} branches")

        for branch in branches:
            curriculum_id = branch["id"]
            branch_name = branch["branchName"]
            print(f"\n[{curriculum_id}] {branch_name}")

            attachments = await fetch_syllabus_list(client, token, curriculum_id)

            for att in attachments:
                encrypt_id = att["encryptAttachmentId"]
                att_name = att.get("attachmentName", att.get("description", encrypt_id))
                out_path = PDF_DIR / str(curriculum_id) / f"{att['attachmentId']}_{att_name}.pdf"
                await download_pdf(client, token, encrypt_id, out_path)
            break

    print("\nFinished Scraping All Branches :]")


if __name__ == "__main__":
    asyncio.run(main())