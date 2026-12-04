import time
from playwright.async_api import Browser, async_playwright, Playwright
from app.config import settings

async def extract_from_evn(browser: Browser):

    # loading the browser and opening the target site
    
    if not settings.pass_evn:
        raise RuntimeError("PASS_EVN is not set")

    page = await browser.new_page()
    await page.goto("http://efaktura.bg")

    # logging in efaktura with credentials
    await page.locator("#login_username").fill(settings.gmail)
    await page.locator("#login_password").fill(settings.pass_evn)
    await page.locator("#login_submit").click()

    # navigating to invoice table section
    await page.goto("https://efaktura.bg/index.php")
    await page.wait_for_load_state("networkidle")

    frRight = page.frame(name="frRight")
    assert frRight is not None
    await frRight.goto("https://efaktura.bg/main.php?page=invPrevRecipient")

    # downloading uncollected invoices
    # TODO
