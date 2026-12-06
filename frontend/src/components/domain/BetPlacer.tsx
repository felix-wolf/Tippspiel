import { useEffect, useState } from "react";
import { Prediction } from "../../models/Bet";
import { BetInput, BetInputItem } from "../design/BetInput";
import { Button } from "../design/Button";
import { Event } from "../../models/Event";
import { User } from "../../models/User";
import { ChevronDown, ChevronRight } from "lucide-react";
import { useBettingPreparation } from "./useBettingPreparation";

type BetPlacerProps = {
  onSave: (selectedItems: Prediction[]) => void;
  event: Event;
  tryLoadExistingBet?: boolean;
  user?: User;
  saveEnabled?: boolean;
  enteringResults: boolean;
};
export function BetPlacer({
  event,
  onSave: _onSave,
  user,
  tryLoadExistingBet = true,
  saveEnabled = true,
  enteringResults,
}: BetPlacerProps) {
  const preparation = useBettingPreparation(event.id);
  const [draft, setDraft] = useState<{
    key: string;
    predictions: BetInputItem[];
  }>();
  const [startListCollapsed, setStartListCollapsed] = useState(true);
  const selectionsNeeded =
    event.numBets * (event.allowPartialPoints && enteringResults ? 2 : 1);
  const selectionKey = `${event.id}:${
    user?.id ?? ""
  }:${tryLoadExistingBet}:${enteringResults}:${selectionsNeeded}`;
  const userBet = tryLoadExistingBet
    ? event.bets?.find((bet) => bet.user_id === user?.id)
    : undefined;
  const items = preparation.data?.choices ?? [];
  const startList = preparation.data?.start_list;
  const starterIds =
    startList?.status === "available" ? startList.participant_ids : undefined;
  const displayStartListEntries = startList?.entries.length
    ? startList.entries
    : items.map((item) => ({
        ...item,
        members: [],
      }));
  const initialPredictions = Array.from(
    { length: selectionsNeeded },
    (_, index) => {
      const prediction = userBet?.predictions.find(
        (prediction) => prediction.predicted_place === index + 1,
      );
      if (!prediction) return { id: undefined, name: "" };
      return (
        items.find((item) => item.id === prediction.object_id) ?? {
          id: prediction.object_id,
          name: prediction.object_name ?? prediction.object_id,
        }
      );
    },
  );
  const placedPredictions =
    draft?.key === selectionKey ? draft.predictions : initialPredictions;
  const invalidPredictions = placedPredictions.flatMap((pick, index) =>
    pick.id && starterIds && !starterIds.includes(pick.id) ? [index + 1] : [],
  );
  const allSelected = placedPredictions.every((pick) => pick.id);
  const unchanged =
    !!userBet &&
    placedPredictions.every(
      (pick, index) =>
        pick.id ===
        userBet.predictions.find(
          (prediction) => prediction.predicted_place === index + 1,
        )?.object_id,
    );
  const completed =
    !!preparation.data &&
    allSelected &&
    !unchanged &&
    invalidPredictions.length === 0;
  const startListEntityLabel =
    event.type.betting_on === "countries" ? "Länder" : "Athleten";

  useEffect(() => {
    setStartListCollapsed(true);
    setDraft(undefined);
  }, [selectionKey]);

  function onSelectItem(item: BetInputItem, place: number) {
    setDraft((currentDraft) => {
      const currentPredictions =
        currentDraft?.key === selectionKey
          ? currentDraft.predictions
          : initialPredictions;
      const predictions = currentPredictions.map((pick, index) => {
        if (index === place - 1) return item;
        return item.id && pick.id === item.id
          ? { id: undefined, name: "" }
          : pick;
      });
      return { key: selectionKey, predictions };
    });
  }

  function onSave() {
    if (!completed || !saveEnabled) return;
    _onSave(
      placedPredictions.map(
        (pick, index) =>
          new Prediction(
            undefined,
            userBet?.id,
            index + 1,
            pick.id!,
            pick.name,
            undefined,
            undefined,
            undefined,
          ),
      ),
    );
  }

  return (
    <form
      className="backdrop-blur-md bg-white/40 border border-white/40 shadow-xl rounded-3xl px-4 sm:px-8 py-6 space-y-6 w-full max-w-6xl"
      onSubmit={(event) => {
        event.preventDefault();
      }}
    >
      {preparation.loading && <p role="status">Auswahl wird geladen …</p>}
      {preparation.error && (
        <div role="alert">
          <p>{preparation.error}</p>
          <Button title="Erneut versuchen" onClick={preparation.retry} />
        </div>
      )}
      {startList && startList.status !== "available" && (
        <p role="status" className="text-sm text-slate-700">
          {startList.message} Du kannst aus den bekannten {startListEntityLabel}{" "}
          wählen.
        </p>
      )}
      <div className="space-y-1">
        <p className="text-sm text-slate-700">
          Wähle deine Top-{placedPredictions.length} für dieses Rennen. Je
          genauer dein Tipp, desto mehr Punkte bekommst du.
        </p>
        {starterIds && (
          <div className="mt-2 rounded-lg border border-sky-200 bg-sky-50/50 p-2">
            <button
              type="button"
              className="flex w-full items-center gap-2 text-left text-xs font-medium text-sky-700"
              onClick={() => setStartListCollapsed(!startListCollapsed)}
            >
              {startListCollapsed ? (
                <ChevronRight size={14} className="text-sky-500" />
              ) : (
                <ChevronDown size={14} className="text-sky-500" />
              )}
              <span>
                ✓ Startliste geladen ({items.length} {startListEntityLabel})
                {startListCollapsed && "- zum Ausklappen klicken"}
              </span>
            </button>
            {!startListCollapsed && (
              <div className="mt-2 max-h-40 overflow-y-auto rounded bg-white/60 p-2 text-xs text-slate-600">
                <p className="mb-2 font-medium text-slate-700">
                  Alle startenden {startListEntityLabel}
                </p>
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-1">
                  {displayStartListEntries.map((item, index) => (
                    <div
                      key={item.id}
                      className="rounded bg-sky-100 px-1.5 py-1 text-slate-700"
                    >
                      <span className="block font-medium">
                        {index + 1}. {item.name}
                      </span>
                      {item.members.length > 0 && (
                        <span className="mt-0.5 block text-[11px] text-slate-600">
                          {item.members
                            .map((member) =>
                              member.leg
                                ? `${member.leg}. ${member.name}`
                                : member.name,
                            )
                            .join(" | ")}
                        </span>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
        {invalidPredictions.length > 0 && (
          <p className="text-xs text-red-600 font-semibold">
            ⚠ Position {invalidPredictions.join(", ")} steht nicht auf der
            Startliste.
          </p>
        )}
      </div>

      {preparation.data &&
        placedPredictions.map((item, index) => (
          <BetInput
            key={`${index} ${item.id} ${item.name}`}
            place={index + 1}
            items={items}
            totalNumOfInputs={selectionsNeeded}
            prev_selected={item}
            onSelect={onSelectItem}
            onClear={() => onSelectItem({ id: undefined, name: "" }, index + 1)}
          />
        ))}

      <Button
        isEnabled={completed && saveEnabled}
        onClick={onSave}
        title={"Speichern"}
        type={"positive"}
      />
    </form>
  );
}
