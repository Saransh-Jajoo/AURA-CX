import { test, expect } from "@playwright/test";

test.describe("HITL + Mailpit (real stack)", () => {
  test.skip(!process.env.E2E_FULL_STACK, "Set E2E_FULL_STACK=1 with API, worker, and Mailpit running");

  test("login has no tokens in web storage; cookies are HttpOnly", async ({ page, context }) => {
    await page.goto("/login");
    // Credentials must be seeded for the environment under test.
    await page.getByLabel(/email/i).fill(process.env.E2E_AGENT_EMAIL || "agent@aurabank.test");
    await page.getByLabel(/password/i).fill(process.env.E2E_AGENT_PASSWORD || "DemoPassword12!@#Aa");
    await page.getByRole("button", { name: /sign in/i }).click();
    await expect(page).toHaveURL(/\/dashboard/);
    const ls = await page.evaluate(() => ({ ...localStorage }));
    const ss = await page.evaluate(() => ({ ...sessionStorage }));
    expect(JSON.stringify(ls).toLowerCase()).not.toMatch(/refresh|access|token/);
    expect(JSON.stringify(ss).toLowerCase()).not.toMatch(/refresh|access|token/);
    const cookies = await context.cookies();
    const access = cookies.find((c) => c.name.includes("access"));
    expect(access?.httpOnly).toBe(true);
  });
});