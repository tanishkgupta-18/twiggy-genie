import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const real = process.env.TWIGGY_LIVE_GEMINI === "1";
const password = "Local-demo-only!9045";
const dish = "Mysore Masala Dosa";
const discovery = "Find Mysore Masala Dosa at Chaat Hub 1.";

function shot(page: Page, path: string) {
  return page.screenshot({
    path: `test-results/phase7/${path}.png`,
    animations: "disabled",
    fullPage: true,
    maskColor: "#e8ded1",
    mask: [page.locator(".account-menu small")],
  });
}

async function createAccount(page: Page, budget = 500) {
  await page.goto("/signup");
  const email = `phase7+${crypto.randomUUID()}@example.com`;
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const auth = page.waitForResponse((response) => response.url().endsWith("/api/auth/signup"));
  await page.getByRole("button", { name: "Create account" }).click();
  const response = await auth;
  expect(response.status()).toBe(201);
  const { token } = await response.json();
  await expect(page.getByRole("heading", { name: "Make it yours." })).toBeVisible();
  const cookie = (await page.context().cookies()).find((item) => item.name === "twiggy_refresh");
  expect(cookie?.httpOnly).toBe(true);
  expect(cookie?.sameSite).toBe("Strict");
  await page.getByLabel("City").selectOption("Bengaluru");
  await page.getByLabel("Dietary preference").selectOption("veg");
  await page.getByLabel("Default per-order budget (₹)").fill(String(budget));
  await page.getByLabel("Peanut", { exact: true }).check();
  await expect(page.getByLabel("Peanut", { exact: true })).toBeChecked();
  return { token, email };
}

async function start(page: Page) {
  await page.getByRole("button", { name: "Save and open Genie" }).click();
  await expect(page.getByRole("heading", { name: "What are you craving?" })).toBeVisible();
}

async function send(page: Page, text: string) {
  await page.getByRole("textbox", { name: "Message Genie" }).fill(text);
  await page.getByRole("button", { name: "Send message" }).click();
}

async function countOrders(page: Page, token: string) {
  const result = await page.request.get("/api/orders", {
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(result.status()).toBe(200);
  return (await result.json()).orders.length as number;
}

async function installSpeechSimulation(page: Page) {
  await page.addInitScript(() => {
    class Recognition {
      lang = "";
      onend?: () => void;
      onerror?: (event: { error: string }) => void;
      onresult?: (event: { results: { transcript: string }[][] }) => void;
      start() {
        document.body.dataset.recognitionLanguage = this.lang;
        if (document.body.dataset.speechMode === "denied") {
          setTimeout(() => this.onerror?.({ error: "not-allowed" }), 0);
        }
      }
      stop() {
        this.onresult?.({ results: [[{ transcript: document.body.dataset.transcript ?? "" }]] });
        this.onend?.();
      }
      abort() {
        this.onend?.();
      }
    }
    Object.defineProperty(window, "SpeechRecognition", { value: Recognition });
    Object.defineProperty(window, "speechSynthesis", {
      value: {
        speak: () => {
          document.body.dataset.speaking = "yes";
        },
        cancel: () => {
          document.body.dataset.speaking = "no";
        },
      },
    });
  });
}

test("speech simulation keeps dictation editable and checkout gated", async ({ page }) => {
  test.skip(real);
  await installSpeechSimulation(page);
  const { token } = await createAccount(page);
  await start(page);
  await page.getByLabel("Speech language").selectOption("hi-IN");
  await page.evaluate((value) => {
    document.body.dataset.transcript = value;
  }, discovery);
  await page.getByRole("button", { name: "Start listening" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Listening…" })).toBeVisible();
  await expect(page.locator("body")).toHaveAttribute("data-recognition-language", "hi-IN");
  await shot(page, "phase9-speech-listening");
  await page.getByRole("button", { name: "Stop listening" }).click();
  const composer = page.getByRole("textbox", { name: "Message Genie" });
  await expect(composer).toHaveValue(discovery);
  await expect(page.getByRole("heading", { name: "Recommended dishes" })).toHaveCount(0);
  await composer.fill(discovery.replace(".", ". "));
  await page.getByRole("button", { name: "Send message" }).click();
  await page.getByRole("button", { name: "Read response aloud" }).last().click();
  await expect(page.locator("body")).toHaveAttribute("data-speaking", "yes");
  await page.getByRole("button", { name: "Stop speaking" }).click();
  await expect(page.locator("body")).toHaveAttribute("data-speaking", "no");
  await page.getByRole("button", { name: `Add ${dish}`, exact: true }).click();
  await page.getByRole("button", { name: "Review order" }).click();
  await expect(page.getByRole("heading", { name: "Review your order" })).toBeVisible();
  await page.evaluate(() => {
    document.body.dataset.transcript = "Haan, order confirm karo.";
  });
  await page.getByRole("button", { name: "Start listening" }).click();
  await page.getByRole("button", { name: "Stop listening" }).click();
  await expect(composer).toHaveValue("Haan, order confirm karo.");
  expect(await countOrders(page, token)).toBe(0);
  await composer.clear();
  await page.getByRole("button", { name: "Confirm order", exact: true }).click();
  await expect(page.getByRole("link", { name: "Track order" })).toBeVisible();
  expect(await countOrders(page, token)).toBe(1);
  await page.evaluate(() => {
    document.body.dataset.speechMode = "denied";
  });
  await page.getByRole("button", { name: "Start listening" }).click();
  await expect(
    page.getByRole("alert").filter({ hasText: "Microphone access was denied" }),
  ).toBeVisible();
  await expect(composer).toBeEditable();
});

test("mobile speech fallback and profile personalization controls", async ({ page }) => {
  test.skip(real);
  await page.addInitScript(() => {
    Object.defineProperty(window, "SpeechRecognition", { value: undefined });
    Object.defineProperty(window, "webkitSpeechRecognition", { value: undefined });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await createAccount(page);
  await start(page);
  await expect(
    page.getByText("Microphone input is unavailable here.", { exact: false }),
  ).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Message Genie" })).toBeEditable();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.goto("/preferences");
  const enabled = page.getByRole("checkbox", { name: "Use my order history" });
  await expect(enabled).toBeChecked();
  await enabled.click();
  await expect(enabled).not.toBeChecked();
  await page.reload();
  await expect(enabled).not.toBeChecked();
  await enabled.click();
  await expect(page.getByText("No learned preferences yet.")).toBeVisible();
  await page.getByRole("button", { name: "Reset learned preferences" }).click();
  await expect(
    page.getByRole("status").filter({ hasText: "Learned preferences reset" }),
  ).toBeVisible();
  await shot(page, "phase9-personalization-mobile");
});

test("landing and protected routes across widths", async ({ page }) => {
  test.skip(real);
  for (const width of [1440, 1280, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Good food. Just ask." })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
    if (width === 1440 || width === 390) await shot(page, `landing-${width}`);
    if (width === 1440) {
      const audit = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze();
      expect(
        audit.violations.map(({ id, nodes }) => [id, nodes.map((node) => node.target)]),
      ).toEqual([]);
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/orders");
  await expect(page).toHaveURL(/\/login\?next=/);
  await expect(page.getByRole("heading", { name: "Welcome back." })).toBeVisible();
  await shot(page, "login");
});

test("scripted ordering, refresh, declined approval, status and cancellation", async ({ page }) => {
  test.skip(real);
  const { token, email } = await createAccount(page);
  await shot(page, "onboarding");
  await start(page);
  await shot(page, "workspace");
  const audit = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
    .analyze();
  expect(audit.violations.map(({ id, nodes }) => [id, nodes.map((node) => node.target)])).toEqual(
    [],
  );
  await send(page, "Make it two.");
  await expect(page.getByText("Which cart item should I change?")).toBeVisible();
  await send(page, discovery);
  await expect(page.getByRole("heading", { name: "Recommended dishes" })).toBeVisible();
  await expect(
    page.locator(".tool-trace").getByRole("listitem").filter({ hasText: "Find compatible dishes" }),
  ).toBeVisible();
  await shot(page, "recommendations");
  await page.getByRole("button", { name: `Add ${dish}`, exact: true }).click();
  const cart = page.getByRole("complementary", { name: "Live cart" });
  await expect(cart.getByText("₹343", { exact: true }).first()).toBeVisible();
  await cart.getByRole("button", { name: `Increase ${dish} quantity` }).click();
  await expect(page.getByRole("alert").filter({ hasText: "spending limit" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Review order" }).click();
  await expect(page.getByRole("heading", { name: "Review your order" })).toBeVisible();
  expect(await countOrders(page, token)).toBe(0);
  await shot(page, "cart-preview");
  await page.getByRole("button", { name: "Decline", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Review your order" })).toHaveCount(0);
  expect(await countOrders(page, token)).toBe(0);
  const refreshed = page.waitForResponse(
    (response) => response.url().endsWith("/api/auth/refresh") && response.ok(),
  );
  await page.reload();
  await refreshed;
  await expect(cart.getByText(dish, { exact: true })).toBeVisible();
  expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
  await page.getByRole("button", { name: "Review order" }).click();
  await page.getByRole("button", { name: "Confirm order", exact: true }).click();
  await expect(page.getByRole("link", { name: "Track order" })).toBeVisible();
  expect(await countOrders(page, token)).toBe(1);
  await page.getByRole("link", { name: "Track order" }).click();
  await expect(page.getByRole("heading", { name: "Track your order" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Order progress" })).toBeVisible();
  await shot(page, "tracking");
  await page.getByRole("button", { name: "Cancel order", exact: true }).click();
  await page.getByRole("button", { name: "Confirm cancellation" }).click();
  await expect(page.getByRole("status").filter({ hasText: /^Cancelled$/ })).toBeVisible();
  await page.getByRole("link", { name: "Order history", exact: true }).click();
  await expect(page.getByRole("link", { name: "View & track" })).toBeVisible();
  await page.getByRole("link", { name: "Genie", exact: true }).click();
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill("wrong-password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "didn’t match" })).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("heading", { name: "Genie", exact: true })).toBeVisible();
});

test("mobile cart, budget, stale preview and separate high-value approval", async ({ page }) => {
  test.skip(real);
  const { token } = await createAccount(page);
  await start(page);
  const cart = page.getByRole("complementary", { name: "Live cart" });
  await cart.getByRole("button", { name: "Increase order budget" }).click();
  await page.getByLabel("New limit (₹)").fill("3000");
  await page.getByRole("button", { name: "Review new limit" }).click();
  await page.getByRole("button", { name: "Approve new limit" }).click();
  await expect(cart.getByText("₹3,000", { exact: true }).first()).toBeVisible();
  expect(await countOrders(page, token)).toBe(0);
  await send(page, discovery);
  await page.getByRole("button", { name: `Add ${dish}`, exact: true }).click();
  await expect(cart.getByText(dish, { exact: true })).toBeVisible();
  await cart.getByRole("button", { name: `Increase ${dish} quantity` }).click();
  await expect(cart.getByLabel("Quantity", { exact: true })).toHaveText("2");
  await cart.getByRole("button", { name: `Decrease ${dish} quantity` }).click();
  await expect(cart.getByLabel("Quantity", { exact: true })).toHaveText("1");
  await cart.getByRole("button", { name: `Remove ${dish}` }).click();
  await expect(cart.getByRole("heading", { name: "Your cart is empty" })).toBeVisible();
  await page.getByRole("button", { name: `Add ${dish}`, exact: true }).click();
  await expect(cart.getByText(dish, { exact: true })).toBeVisible();
  await send(page, "Make it seven.");
  await expect(cart.getByLabel("Quantity", { exact: true })).toHaveText("7");
  for (const width of [1440, 1280, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
    if (width === 1280 || width === 768) await shot(page, `workspace-${width}`);
  }
  await page.getByRole("button", { name: "Open navigation" }).click();
  const menu = page.getByRole("dialog", { name: "Menu" });
  await expect(menu.getByRole("link", { name: "Preferences" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Open navigation" })).toBeFocused();
  await page.getByRole("button", { name: "Open cart, 7 items" }).click();
  await expect(page.getByRole("dialog", { name: "Your cart" })).toBeVisible();
  await shot(page, "mobile-cart");
  await page.getByRole("button", { name: "Review order" }).click();
  await expect(page.getByRole("button", { name: "Approve preview" })).toBeVisible();
  expect(await countOrders(page, token)).toBe(0);
  // Simulate a separate authenticated cart edit after the browser received its preview.
  const separateEdit = await page.request.patch(
    `${process.env.TWIGGY_API_URL || "http://127.0.0.1:18007"}/api/cart/items/D0001`,
    { headers: { Authorization: `Bearer ${token}` }, data: { quantity: 8 } },
  );
  expect(separateEdit.ok()).toBe(true);
  await page.getByRole("button", { name: "Approve preview" }).click();
  await expect(page.getByRole("region", { name: "Order preview" })).toContainText("₹2,744");
  expect(await countOrders(page, token)).toBe(0);
  await page.getByRole("button", { name: "Approve preview" }).click();
  await expect(page.getByRole("heading", { name: "Confirm high-value order" })).toBeVisible();
  expect(await countOrders(page, token)).toBe(0);
  await shot(page, "mobile-high-value");
  await page.getByRole("button", { name: "Confirm high-value order" }).click();
  await expect(page.getByRole("link", { name: "Track order" })).toBeVisible();
  expect(await countOrders(page, token)).toBe(1);
});

test("preferences, explore filters, and explicit masked MCP credentials", async ({ page }) => {
  test.skip(real);
  await createAccount(page);
  await start(page);
  await page.getByRole("link", { name: "Preferences" }).click();
  await page.getByLabel("Default per-order budget (₹)").fill("800");
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.locator(".toast")).toContainText("Preferences saved");
  await page.getByRole("link", { name: "Explore" }).click();
  await page.getByLabel("Search", { exact: true }).fill("Chaat Hub 1");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Chaat Hub 1", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Explore the catalog" })).toBeVisible();
  await shot(page, "explore");
  await page.getByRole("link", { name: "MCP integration" }).click();
  await expect(page.getByRole("heading", { name: "Connect with MCP" })).toBeVisible();
  await shot(page, "mcp-settings");
  await page.getByRole("button", { name: "Generate MCP token", exact: true }).click();
  await expect(page.getByLabel("MCP bearer token", { exact: true })).toHaveAttribute(
    "type",
    "password",
  );
  await expect(page.getByText(/Expires .*local time/)).toBeVisible();
  await page.getByRole("button", { name: "Copy token" }).click();
  await expect(page.getByRole("button", { name: "Copied" })).toBeVisible();
  await expect(page.locator(".toast")).toContainText("MCP token copied");
});

test("live Gemini through the rendered ordering workflow", async ({ page }) => {
  test.skip(!real);
  const { token } = await createAccount(page);
  await start(page);
  const discoveryStream = page.waitForResponse((response) => response.url().endsWith("/turns"));
  await send(page, discovery);
  await expect(page.getByRole("heading", { name: "Recommended dishes" })).toBeVisible({
    timeout: 35000,
  });
  await expect(
    page.locator(".tool-trace").getByRole("listitem").filter({ hasText: "Find compatible dishes" }),
  ).toBeVisible();
  const terminal = (await (await discoveryStream).text())
    .split("\n")
    .find((line) => line.startsWith("data: ") && line.includes('"type":"turn_finished"'));
  expect(terminal).toBeTruthy();
  const metrics = JSON.parse(terminal?.slice(6) ?? "{}").metrics;
  expect(metrics.model_calls).toBeGreaterThan(0);
  await shot(page, "live-recommendations");
  await page.getByRole("button", { name: `Add ${dish}`, exact: true }).click();
  const cart = page.getByRole("complementary", { name: "Live cart" });
  await expect(cart.getByText(dish, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Review order" }).click();
  await expect(page.getByRole("heading", { name: "Review your order" })).toBeVisible();
  expect(await countOrders(page, token)).toBe(0);
  await page.getByRole("button", { name: "Confirm order", exact: true }).click();
  await expect(page.getByRole("link", { name: "Track order" })).toBeVisible();
  expect(await countOrders(page, token)).toBe(1);
  await page.getByRole("link", { name: "Track order" }).click();
  await expect(page.getByRole("heading", { name: "Order progress" })).toBeVisible();
  await shot(page, "live-tracking");
  console.log(
    JSON.stringify({
      provider: "gemini",
      dish: "D0001",
      ordersBeforeApproval: 0,
      ordersAfterApproval: 1,
      metrics,
    }),
  );
});

test("interrupted SSE resumes the same cart turn", async ({ page }) => {
  test.skip(real);
  await createAccount(page);
  await start(page);
  await send(page, discovery);
  const add = page.getByRole("button", { name: `Add ${dish}`, exact: true });
  await expect(add).toBeEnabled();
  const attempts: { cursor: string | undefined; body: string | null }[] = [];
  await page.route("**/api/conversations/*/turns", async (route) => {
    attempts.push({
      cursor: route.request().headers()["last-event-id"],
      body: route.request().postData(),
    });
    if (attempts.length > 1) {
      await route.continue();
      return;
    }
    const actual = await route.fetch();
    const first = (await actual.text()).split("\n\n")[0];
    await route.fulfill({
      status: actual.status(),
      contentType: "text/event-stream",
      body: `${first}\n\n`,
    });
  });
  await add.click();
  const cart = page.getByRole("complementary", { name: "Live cart" });
  await expect(cart.getByLabel("Quantity", { exact: true })).toHaveText("1");
  expect(attempts).toHaveLength(2);
  expect(attempts[1]).toEqual({ cursor: "1", body: attempts[0].body });
  await expect(page.getByRole("region", { name: "Recommended dishes" })).toHaveCount(1);
});

test("historical cards survive navigation and switching requires a fresh confirmation", async ({
  page,
}) => {
  test.skip(real);
  const { email } = await createAccount(page, 1000);
  await start(page);
  const cart = page.getByRole("complementary", { name: "Live cart" });
  const budget = cart.getByRole("region", { name: "Per-order budget" });
  await expect(budget.getByText("₹1,000 remaining for this order")).toBeVisible();
  await expect(budget.getByRole("progressbar")).toHaveAttribute("value", "0");
  await send(page, discovery);
  const past = page.locator(".messages").getByRole("region", { name: "Recommended dishes" });
  await expect(past).toHaveCount(1);
  await send(page, "Suggest a sweet dish.");
  await expect(past).toHaveCount(2);
  await expect(past.nth(0).getByRole("heading", { name: dish, exact: true })).toBeVisible();
  await expect(past.nth(1).getByText("Dessert-style option").first()).toBeVisible();
  await shot(page, "phase71-history");
  const url = page.url();
  await page.reload();
  await expect(past).toHaveCount(2);
  await page.getByRole("button", { name: "New conversation" }).click();
  await expect(past).toHaveCount(0);
  const original = new URL(url).searchParams.get("conversation");
  expect(original).toBeTruthy();
  await page.goto(url);
  await expect(past).toHaveCount(2);
  await page.getByRole("link", { name: "Explore" }).click();
  await page.goto(url);
  await expect(past).toHaveCount(2);
  await page.getByRole("button", { name: "Log out" }).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const login = page.waitForResponse((response) => response.url().endsWith("/api/auth/login"));
  await page.getByRole("button", { name: "Sign in" }).click();
  const { token } = await (await login).json();
  await expect(page.getByRole("heading", { name: "Genie", exact: true })).toBeVisible();
  await page.goto(url);
  await expect(past).toHaveCount(2);
  const historicalAdd = past.nth(0).getByRole("button", { name: `Add ${dish}`, exact: true });
  await historicalAdd.evaluate((button) => {
    if (button instanceof HTMLButtonElement) {
      button.click();
      button.click();
    }
  });
  await expect(page.locator(".toast")).toContainText("Dish added");
  await expect(cart.getByLabel("Quantity", { exact: true })).toHaveText("1");
  const addOther = past.nth(1).getByRole("button", { name: /^Add / }).first();
  await addOther.click();
  const switchDialog = page.getByRole("dialog", { name: "Switch restaurants?" });
  await expect(switchDialog).toBeVisible();
  await shot(page, "phase71-switch");
  await switchDialog.getByRole("button", { name: "Keep current cart" }).click();
  await expect(cart.getByText(dish, { exact: true })).toBeVisible();
  await addOther.click();
  const changed = await page.request.patch(
    `${process.env.TWIGGY_API_URL || "http://127.0.0.1:18007"}/api/cart/items/D0001`,
    {
      data: { quantity: 2 },
      headers: { Authorization: `Bearer ${token}` },
    },
  );
  expect(changed.ok()).toBeTruthy();
  await switchDialog.getByRole("button", { name: "Replace cart" }).click();
  await expect(page.locator(".toast")).toContainText("Your cart changed");
  await expect(cart.getByLabel("Quantity", { exact: true })).toHaveText("2");
  await addOther.click();
  await switchDialog.getByRole("button", { name: "Replace cart" }).click();
  await expect(page.locator(".toast")).toContainText("Cart replaced");
  await expect(cart.getByText(dish, { exact: true })).toHaveCount(0);
  await expect(past).toHaveCount(2);
  const lowered = await page.request.patch("/api/profile", {
    data: { budget: 100 },
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(lowered.ok()).toBe(true);
  const currentDish = await cart.locator(".cart-lines strong").first().textContent();
  await historicalAdd.click();
  await switchDialog.getByRole("button", { name: "Replace cart" }).click();
  await expect(page.locator(".toast")).toContainText("spending limit");
  await expect(cart.locator(".cart-lines strong").first()).toHaveText(currentDish ?? "");
  expect(await countOrders(page, token)).toBe(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await shot(page, "phase71-history-mobile");
});

test("historical cards can add from another restaurant after emptying, clearing and checkout", async ({
  page,
}) => {
  test.skip(real);
  await createAccount(page, 1000);
  await start(page);
  const cart = page.getByRole("complementary", { name: "Live cart" });
  const cards = page.locator(".messages").getByRole("region", { name: "Recommended dishes" });
  const dialog = page.getByRole("dialog", { name: "Switch restaurants?" });
  await send(page, discovery);
  await expect(cards).toHaveCount(1);
  await send(page, "Suggest a sweet dish.");
  await expect(cards).toHaveCount(2);
  const first = cards.nth(0).getByRole("button", { name: `Add ${dish}`, exact: true });
  const second = cards.nth(1).getByRole("button", { name: /^Add / }).first();
  await first.click();
  await cart.getByRole("button", { name: `Remove ${dish}` }).click();
  await expect(cart.getByText("₹0", { exact: true })).toBeVisible();
  await second.click();
  await expect(cart.getByLabel("Quantity", { exact: true })).toHaveText("1");
  await expect(dialog).toHaveCount(0);
  await cart.getByRole("button", { name: "Clear cart" }).click();
  await page
    .getByRole("dialog", { name: "Clear your cart?" })
    .getByRole("button", { name: "Clear cart" })
    .click();
  await expect(cart.getByText("₹0", { exact: true })).toBeVisible();
  await first.click();
  await expect(cart.getByText(dish, { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Review order" }).click();
  await page.getByRole("button", { name: "Confirm order", exact: true }).click();
  await expect(page.getByRole("link", { name: "Track order" })).toBeVisible();
  await second.click();
  await expect(cart.getByLabel("Quantity", { exact: true })).toHaveText("1");
  await expect(dialog).toHaveCount(0);
});

test("restaurant, menu and advisory turns keep their original artifacts", async ({ page }) => {
  test.skip(real);
  const { token } = await createAccount(page);
  await start(page);
  await send(page, "Which restaurant has the best rating?");
  const history = page.locator(".messages");
  const restaurants = history.getByRole("region", { name: "Recommended restaurants" });
  await expect(restaurants).toBeVisible();
  await expect(restaurants.getByText(/Restaurant rating/).first()).toBeVisible();
  await expect(
    history.getByRole("listitem").filter({ hasText: "Find compatible restaurants" }),
  ).toBeVisible();
  await send(page, "Show me the menu of that restaurant.");
  await expect(
    history.getByRole("listitem").filter({ hasText: "Read restaurant menu" }),
  ).toBeVisible();
  await expect(history.getByRole("region", { name: "Recommended dishes" })).toBeVisible();
  await send(page, "Why did you recommend this dish?");
  await expect(history.getByText("Which dish would you like me to explain?")).toBeVisible();
  await send(page, "Which dish should I avoid?");
  await expect(
    history.getByText("Should I compare allergens, diet, spice, price, or delivery time?"),
  ).toBeVisible();
  await page.reload();
  await expect(restaurants).toHaveCount(1);
  await expect(history.getByRole("region", { name: "Recommended dishes" })).toHaveCount(1);
  expect(await countOrders(page, token)).toBe(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await shot(page, "phase72-restaurants");
});
