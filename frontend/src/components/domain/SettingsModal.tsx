import { DialogModal } from "../design/Dialog.tsx";
import { Button } from "../design/Button.tsx";
import { TextField } from "../design/TextField.tsx";
import { useEffect, useRef, useState } from "react";
import { Game } from "../../models/Game.ts";
import {
  NotificationHelper,
  NotificationSettings,
} from "../../models/NotificationHelper.ts";
import { Shakable } from "../design/Shakable.tsx";
import { ColorUpdater } from "./ColorUpdater.tsx";
import { useCurrentUser } from "../../contexts/UserContext";
import useFetch from "../../useFetch.tsx";
import { Bell, Check, Palette } from "lucide-react";

type SettingsModalProps = {
  isOpen: boolean;
  onClose: () => void;
  isCreator: boolean;
  game: Game;
  onGameDeleted: () => void;
  onGameUpdated: () => void;
  onGameLeft: () => void;
};

export function SettingsModal({
  isOpen,
  onClose: _onClose,
  game,
  isCreator,
  onGameDeleted: _onGameDeleted,
  onGameUpdated: _onGameUpdated,
  onGameLeft,
}: SettingsModalProps) {
  const user = useCurrentUser();
  const [gameName, setGameName] = useState(game.name);
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState<"delete" | "leave" | null>(null);
  const [pending, setPending] = useState(false);
  const submitting = useRef(false);
  const [error, setError] = useState("");
  const canDelete = isCreator || user?.isAdmin === true;
  const canLeave = !isCreator && game.players.some((player) => player.id === user?.id);

  const [pushShaking, setPushShaking] = useState(false);
  const [testPushShaking, setTestPushShaking] = useState(false);
  const [reminderShaking, setReminderShaking] = useState(false);
  const [resultsShaking, setResultsShaking] = useState(false);
  const [actionButtonShaking, setActionButtonShaking] = useState(false);
  const [notificationRegisterSuccess, setNotificationRegisterSuccess] =
    useState(false);
  const [sendTestNotificationSuccess, setSendTestNotificationSuccess] =
    useState(false);


  const settingsFetchValues = useFetch<NotificationSettings>({
    key: "notificationSettings",
    initialEnabled: false,
    cache: { enabled: false },
    func: NotificationHelper.getSettings,
    args: [],
  });

  const { data: settings, refetch: refetchSettings } = settingsFetchValues;

  useEffect(() => {
    setNotificationRegisterSuccess(false);
    if (isOpen) refetchSettings(true);
    // useFetch returns a new refetch function on every render; refresh on opening or user changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, user?.id]);

  function close() {
    if (!submitting.current) _onClose();
  }

  async function confirmAction() {
    if (!confirmation || submitting.current) return;
    submitting.current = true;
    setPending(true);
    setError("");
    try {
      if (confirmation === "delete") {
        await game.delete();
        _onGameDeleted();
      } else {
        await game.leave();
        onGameLeft();
      }
    } catch {
      setError(confirmation === "delete"
        ? "Das Tippspiel konnte nicht gelöscht werden. Bitte versuche es erneut."
        : "Das Tippspiel konnte nicht verlassen werden. Bitte versuche es erneut.");
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }

  const hasPasswordInput = !game.hasPassword && password !== "";
  const canSave = isCreator && !pending && !!gameName.trim()
    && (!hasPasswordInput || !!password.trim())
    && (gameName !== game.name || hasPasswordInput);

  async function onSaveSettings() {
    if (!canSave || submitting.current) return;
    submitting.current = true;
    setPending(true);
    setError("");
    try {
      await game.saveSettings(gameName, hasPasswordInput ? password : undefined);
      setPassword("");
      _onGameUpdated();
      _onClose();
    } catch {
      setError("Das Tippspiel konnte nicht gespeichert werden. Bitte versuche es erneut oder lade es neu.");
      setActionButtonShaking(true);
      setTimeout(() => setActionButtonShaking(false), 300);
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }

  return (
    <DialogModal
      title={confirmation ? (confirmation === "delete" ? "Tippspiel löschen?" : "Tippspiel verlassen?") : "Einstellungen"}
      subtitle="Tippspiel & Benachrichtigungen"
      isOpened={isOpen}
      onClose={close}
      type="edit"
      onActionClick={() => { void onSaveSettings(); }}
      actionButtonTitle={isCreator && !confirmation ? "Speichern" : undefined}
      actionButtonEnabled={canSave}
      neutralButtonTitle={isCreator && !confirmation ? "Abbrechen" : undefined}
      onNeutralClick={close}
      shakingActionButton={actionButtonShaking}
    >
      {confirmation ? (
        <section className="space-y-4">
          <p>Tippspiel: <strong>{game.name}</strong></p>
          <p>{confirmation === "delete"
            ? "Das Tippspiel verschwindet für alle Spieler. Die Daten bleiben zur Wiederherstellung gespeichert."
            : "Du verlässt das Tippspiel und verschwindest aus der aktiven Spielerliste und Wertung. Deine Tipps bleiben gespeichert und sind nach einem erneuten Beitritt wieder verfügbar."}</p>
          {error && <p role="alert" className="text-red-300">{error}</p>}
          <div className="flex gap-3">
            <Button title="Abbrechen" isEnabled={!pending} onClick={() => { setConfirmation(null); setError(""); }} />
            <Button title={pending ? "Bitte warten…" : confirmation === "delete" ? "Tippspiel löschen" : "Tippspiel verlassen"}
              type="negative" isEnabled={!pending} onClick={() => { void confirmAction(); }} />
          </div>
        </section>
      ) : (<>
      {/* GRAPH SECTION */}
      <section>
        <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
          <Palette size={14} />
          Graph
        </h3>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-slate-200">
            <span className="inline-block w-4 h-4 rounded-full bg-gradient-to-r from-sky-400 to-blue-500" />
            <span>Farbschema für den Punktestand-Graphen</span>
          </div>
          {user && (
            <ColorUpdater
              user={user}
              onUpdated={_onGameUpdated}
            />
          )}
        </div>
      </section>

      {/* DIVIDER */}
      <div className="border-t border-white/10" />

      {/* NOTIFICATIONS */}
      <section>
        <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-400 mb-3">
          <Bell size={14} />
          Benachrichtigungen
        </h3>

        <div className="space-y-3">
          {/* Push enable */}
          <Shakable shaking={pushShaking}>
            <button onClick={() => {
              NotificationHelper.registerDevice()
                .then(() => {
                  setNotificationRegisterSuccess(true);
                  refetchSettings(true);
                })
                .catch((error) => {
                  console.log(error);
                  setPushShaking(true);
                  setNotificationRegisterSuccess(false);
                  setTimeout(() => setPushShaking(false), 300);
                });
            }} className="flex flex-row justify-center items-center gap-2 w-full rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 py-2.5 text-sm font-semibold text-center shadow-md hover:from-sky-400 hover:to-blue-500 transition">
              Push-Benachrichtigungen aktivieren {(notificationRegisterSuccess || (!settingsFetchValues.loading && !settingsFetchValues.error && settings?.pushEnabled)) && (<Check className="" />)}
            </button>
          </Shakable>
          <Shakable shaking={testPushShaking}>
            <button onClick={() => {
              NotificationHelper.sendTestNotification()
                .then(() => {
                  setSendTestNotificationSuccess(true);
                })
                .catch((error) => {
                  console.log(error);
                  setTimeout(() => setTestPushShaking(false), 300);
                });
            }}
              className="flex flex-row justify-center items-center gap-2  w-full rounded-xl bg-slate-800 py-2 text-xs font-medium text-slate-100 hover:bg-slate-700 transition">
              Testbenachrichtigung senden {sendTestNotificationSuccess && (<Check className="" />)}
            </button>
          </Shakable>

          <p className="mt-1 text-xs text-slate-400">
            Benachrichtigungen erhalten bei…
          </p>

          {/* Triggers */}
          <div className="space-y-2">
            <NotificationOption
              label="neuen Ergebnissen"
              enabled={settings?.results}
              shaking={resultsShaking}
              onStateChange={(newValue) => {
                NotificationHelper.saveNotificationSetting(
                  "results",
                  newValue ? 1 : 0,
                )
                  .then(() => {
                    refetchSettings(true);
                  })
                  .catch(() => {
                    setResultsShaking(true);
                    setTimeout(() => setResultsShaking(false), 300);
                  });
              }} />
            <NotificationOption
              label="fehlenden Tipps (1h vorher)"
              enabled={settings?.reminder}
              shaking={reminderShaking}
              onStateChange={(newValue) => {
                NotificationHelper.saveNotificationSetting(
                  "reminder",
                  newValue ? 1 : 0,
                )
                  .then(() => {
                    refetchSettings(true);
                  })
                  .catch(() => {
                    setReminderShaking(true);
                    setTimeout(() => setReminderShaking(false), 300);
                  });
              }} />
          </div>
        </div>
      </section>


      {/* GAME META */}
      {isCreator && (
        <>
          {/* DIVIDER */}
          <div className="border-t border-white/10" />
          <section>
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
              Spiel
            </h3>
            <label className="block text-xs mb-1 text-slate-300">
              Name des Tippspiels
            </label>
            <TextField
              onInput={(text) => setGameName(text)}
              placeholder={gameName}
              initialValue={gameName}
            />
            {!game.hasPassword && (
              <div className="mt-4 space-y-2">
                <label className="block space-y-2 text-slate-200">
                  <span>Passwort festlegen</span>
                  <TextField type="password" autoComplete="new-password"
                    placeholder="Passwort für neue Spieler" onInput={setPassword} />
                </label>
                <p className="text-xs text-slate-400">
                  Bestehende Spieler behalten ihren Zugang. Neue Spieler benötigen nach dem Speichern das Passwort.
                  Ein einmal festgelegtes Passwort kann nicht geändert oder entfernt werden.
                </p>
              </div>
            )}
            {error && <p role="alert" className="mt-3 text-red-300">{error}</p>}
          </section>
        </>
      )}
      {(canDelete || canLeave) && (
        <section className="border-t border-white/10 pt-4">
          {canDelete && <Button title="Tippspiel löschen" type="negative" isEnabled={!pending} onClick={() => { setError(""); setConfirmation("delete"); }} />}
          {canLeave && <Button title="Tippspiel verlassen" isEnabled={!pending} onClick={() => { setError(""); setConfirmation("leave"); }} />}
        </section>
      )}
      </>)}
    </DialogModal>
  );
}

type NotificationOptionProps = {
  label: string;
  enabled?: boolean;
  onStateChange: (newValue: boolean) => void;
  shaking: boolean;
};

// small helper component for the notification list
function NotificationOption({ label, enabled, onStateChange, shaking }: NotificationOptionProps) {
  return (
    <Shakable shaking={shaking}>
      <div onClick={() => onStateChange(!enabled)} className="flex items-center justify-between rounded-xl bg-slate-800 px-3 py-2">
        <span className="text-xs text-slate-100">{label}</span>
        {enabled ? (
          <span className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-sky-500 text-slate-900">
            <Check size={14} />
          </span>
        ) : (
          <span className="inline-block w-4 h-4 rounded-full border border-slate-500" />
        )}
      </div>
    </Shakable>
  );
}
