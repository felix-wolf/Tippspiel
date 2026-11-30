import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NotificationHelper } from "../src/models/NotificationHelper";

vi.mock("../src/main.tsx", () => ({ messaging: {} }));
vi.mock("firebase/messaging", () => ({ getToken: vi.fn() }));

describe("loaded push notification status", () => {
  const getSubscription = vi.fn();
  const getRegistration = vi.fn();
  const requestPermission = vi.fn();

  beforeEach(() => {
    vi.stubGlobal("Notification", { permission: "granted", requestPermission });
    vi.stubGlobal("navigator", {
      userAgent: "Browser & Device",
      serviceWorker: { getRegistration },
    });
    getSubscription.mockResolvedValue({ endpoint: "existing-subscription" });
    getRegistration.mockResolvedValue({ pushManager: { getSubscription } });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({
      ok: true,
      text: async () => JSON.stringify({ reminder_notification: 0, results_notification: 1 }),
    }));
  });

  afterEach(() => {
    expect(requestPermission).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("reports enabled push for an existing subscription and saved registration", async () => {
    expect(await NotificationHelper.getSettings()).toEqual({ pushEnabled: true, reminder: false, results: true });
    expect(getRegistration).toHaveBeenCalledWith("/firebase-cloud-messaging-push-scope");
    expect(fetch).toHaveBeenCalledWith("/api/notification/settings?platform=Browser%20%26%20Device", undefined);
  });

  it.each(["default", "denied"])("reports disabled push when permission is %s", async (permission) => {
    vi.stubGlobal("Notification", { permission, requestPermission });
    expect((await NotificationHelper.getSettings()).pushEnabled).toBe(false);
    expect(getRegistration).not.toHaveBeenCalled();
  });

  it("does not treat permission alone as an active subscription", async () => {
    getSubscription.mockResolvedValue(null);
    expect((await NotificationHelper.getSettings()).pushEnabled).toBe(false);
  });

  it("handles a missing worker", async () => {
    getRegistration.mockResolvedValue(undefined);
    expect((await NotificationHelper.getSettings()).pushEnabled).toBe(false);
  });

  it("preserves preferences when checking the subscription fails", async () => {
    getSubscription.mockRejectedValue(new Error("unavailable"));
    expect(await NotificationHelper.getSettings()).toEqual({ pushEnabled: false, reminder: false, results: true });
  });

  it("handles browsers without notification APIs", async () => {
    vi.stubGlobal("Notification", undefined);
    vi.stubGlobal("navigator", { userAgent: "Browser & Device" });
    expect((await NotificationHelper.getSettings()).pushEnabled).toBe(false);
  });

  it("does not report enabled push without a saved device registration", async () => {
    vi.mocked(fetch).mockResolvedValue({
      ok: false, status: 404,
      text: async () => JSON.stringify({ error: "Not registered" }),
    } as Response);
    await expect(NotificationHelper.getSettings()).rejects.toMatchObject({ status: 404 });
  });
});
