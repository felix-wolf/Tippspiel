import React from "react";
import { act, create, ReactTestRenderer } from "react-test-renderer";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BetPlacer } from "../src/components/domain/BetPlacer";
import { BetInput } from "../src/components/design/BetInput";
import { Button } from "../src/components/design/Button";
import { Bet } from "../src/models/Bet";
import { BettingPreparation, Event } from "../src/models/Event";
import { EventType } from "../src/models/EventType";
import { User } from "../src/models/User";

vi.mock("../src/components/design/BetInput", () => ({ BetInput: () => null }));

const newcomer = { id: "persisted-newcomer", name: "New Participant" };
function prepared(
  status: BettingPreparation["start_list"]["status"] = "available",
): BettingPreparation {
  return {
    choices: [newcomer],
    start_list: {
      status,
      participant_ids: status === "available" ? [newcomer.id] : [],
      entries: [],
      message: status === "available" ? null : "Keine Startliste verfügbar.",
    },
  };
}

function event(
  id = "event-1",
  bets: Bet[] = [],
  countries = false,
  partial = false,
) {
  return new Event(
    id,
    "Race",
    "game",
    new EventType(
      "type",
      "men",
      "Men",
      "biathlon",
      countries ? "countries" : "athletes",
    ),
    "2027-01-01",
    1,
    5,
    partial,
    bets,
    [],
    [],
  );
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

let renderer: ReactTestRenderer;
afterEach(() => {
  if (renderer) act(() => renderer.unmount());
  vi.restoreAllMocks();
});

function saveButton() {
  return renderer.root
    .findAllByType(Button)
    .find((button) => button.props.title === "Speichern")!;
}

describe("betting preparation", () => {
  it("waits for preparation, then offers the newcomer immediately and saves their canonical ID", async () => {
    const request = deferred<BettingPreparation>();
    const prepare = vi
      .spyOn(Event, "prepareBetting")
      .mockReturnValue(request.promise);
    const onSave = vi.fn();
    await act(async () => {
      renderer = create(
        <BetPlacer event={event()} enteringResults={false} onSave={onSave} />,
      );
    });
    expect(renderer.root.findAllByType(BetInput)).toHaveLength(0);
    expect(saveButton().props.isEnabled).toBe(false);
    expect(JSON.stringify(renderer.toJSON())).toContain("Auswahl wird geladen");
    await act(async () => request.resolve(prepared()));
    const input = renderer.root.findByType(BetInput);
    expect(input.props.items).toEqual([newcomer]);
    act(() => input.props.onSelect(newcomer, 1));
    expect(saveButton().props.isEnabled).toBe(true);
    act(() => saveButton().props.onClick());
    expect(onSave.mock.calls[0][0][0].object_id).toBe(newcomer.id);
    expect(prepare).toHaveBeenCalledTimes(1);
    act(() => renderer.root.findByType(BetInput).props.onClear());
    expect(
      renderer.root.findByType(BetInput).props.prev_selected.id,
    ).toBeUndefined();
    expect(saveButton().props.isEnabled).toBe(false);
  });

  it("ignores a previous event's late response and resets its selections", async () => {
    const oldRequest = deferred<BettingPreparation>();
    const newRequest = deferred<BettingPreparation>();
    vi.spyOn(Event, "prepareBetting")
      .mockReturnValueOnce(oldRequest.promise)
      .mockReturnValueOnce(newRequest.promise);
    const onSave = vi.fn();
    await act(async () => {
      renderer = create(
        <BetPlacer
          event={event("old")}
          enteringResults={false}
          onSave={onSave}
        />,
      );
    });
    await act(async () => {
      renderer.update(
        <BetPlacer
          event={event("new")}
          enteringResults={false}
          onSave={onSave}
        />,
      );
    });
    await act(async () => newRequest.resolve(prepared()));
    act(() => renderer.root.findByType(BetInput).props.onSelect(newcomer, 1));
    await act(async () =>
      oldRequest.resolve({
        ...prepared(),
        choices: [{ id: "old-athlete", name: "Old athlete" }],
      }),
    );
    expect(renderer.root.findByType(BetInput).props.items).toEqual([newcomer]);
    expect(renderer.root.findByType(BetInput).props.prev_selected).toEqual(
      newcomer,
    );
  });

  it("discards a draft when switching to another event", async () => {
    vi.spyOn(Event, "prepareBetting").mockResolvedValue(prepared());
    const onSave = vi.fn();
    await act(async () => {
      renderer = create(
        <BetPlacer
          event={event("old")}
          enteringResults={false}
          onSave={onSave}
        />,
      );
    });
    act(() => renderer.root.findByType(BetInput).props.onSelect(newcomer, 1));
    await act(async () => {
      renderer.update(
        <BetPlacer
          event={event("new")}
          enteringResults={false}
          onSave={onSave}
        />,
      );
    });
    expect(
      renderer.root.findByType(BetInput).props.prev_selected.id,
    ).toBeUndefined();
    expect(saveButton().props.isEnabled).toBe(false);
  });

  it("allows catalogue picks with an explanation when the startlist is unavailable", async () => {
    vi.spyOn(Event, "prepareBetting").mockResolvedValue(
      prepared("unavailable"),
    );
    await act(async () => {
      renderer = create(
        <BetPlacer event={event()} enteringResults={false} onSave={vi.fn()} />,
      );
    });
    expect(JSON.stringify(renderer.toJSON())).toContain(
      "Keine Startliste verfügbar.",
    );
    act(() => renderer.root.findByType(BetInput).props.onSelect(newcomer, 1));
    expect(saveButton().props.isEnabled).toBe(true);
  });

  it("keeps saving disabled on failure and retries preparation", async () => {
    const prepare = vi
      .spyOn(Event, "prepareBetting")
      .mockRejectedValueOnce(new Error("failed"))
      .mockResolvedValueOnce(prepared());
    await act(async () => {
      renderer = create(
        <BetPlacer event={event()} enteringResults={false} onSave={vi.fn()} />,
      );
    });
    expect(saveButton().props.isEnabled).toBe(false);
    expect(renderer.root.findAllByType(BetInput)).toHaveLength(0);
    await act(async () =>
      renderer.root
        .findAllByType(Button)
        .find((button) => button.props.title === "Erneut versuchen")!
        .props.onClick(),
    );
    expect(renderer.root.findByType(BetInput).props.items).toEqual([newcomer]);
    expect(prepare).toHaveBeenCalledTimes(2);
  });

  it("preserves a saved non-starter by name and requires replacement before saving", async () => {
    vi.spyOn(Event, "prepareBetting").mockResolvedValue(prepared());
    const bet = Bet.fromJson({
      id: "bet",
      user_id: "player",
      predictions: [
        {
          object_id: "withdrawn",
          object_name: "Withdrawn Athlete",
          predicted_place: 1,
        },
      ],
    });
    await act(async () => {
      renderer = create(
        <BetPlacer
          event={event("race", [bet])}
          user={new User("player", "Player", "red")}
          enteringResults={false}
          onSave={vi.fn()}
        />,
      );
    });
    expect(renderer.root.findByType(BetInput).props.prev_selected).toEqual({
      id: "withdrawn",
      name: "Withdrawn Athlete",
    });
    expect(JSON.stringify(renderer.toJSON())).toContain(
      "steht nicht auf der Startliste",
    );
    expect(saveButton().props.isEnabled).toBe(false);
    act(() => renderer.root.findByType(BetInput).props.onSelect(newcomer, 1));
    expect(saveButton().props.isEnabled).toBe(true);
  });

  it("initializes the selected user's saved bet without reloading choices", async () => {
    const prepare = vi
      .spyOn(Event, "prepareBetting")
      .mockResolvedValue(prepared());
    const bet = Bet.fromJson({
      id: "bet",
      user_id: "player",
      predictions: [
        {
          object_id: newcomer.id,
          object_name: newcomer.name,
          predicted_place: 1,
        },
      ],
    });
    const savedEvent = event("race", [bet]);
    await act(async () => {
      renderer = create(
        <BetPlacer
          event={savedEvent}
          user={new User("player", "Player", "red")}
          enteringResults={false}
          onSave={vi.fn()}
        />,
      );
    });
    expect(renderer.root.findByType(BetInput).props.prev_selected).toEqual(
      newcomer,
    );
    expect(saveButton().props.isEnabled).toBe(false);
    await act(async () => {
      renderer.update(
        <BetPlacer
          event={savedEvent}
          user={new User("other", "Other", "red")}
          enteringResults={false}
          onSave={vi.fn()}
        />,
      );
    });
    expect(
      renderer.root.findByType(BetInput).props.prev_selected.id,
    ).toBeUndefined();
    expect(prepare).toHaveBeenCalledTimes(1);
  });

  it.each([false, true])(
    "supports missing-bet/manual-result callers (enteringResults=%s)",
    async (enteringResults) => {
      const countries = {
        ...prepared(),
        choices: [{ id: "GER", name: "Germany" }],
      };
      countries.start_list.participant_ids = ["GER"];
      vi.spyOn(Event, "prepareBetting").mockResolvedValue(countries);
      const onSave = vi.fn();
      await act(async () => {
        renderer = create(
          <BetPlacer
            event={event("relay", [], true, true)}
            user={new User("missing", "Missing", "red")}
            tryLoadExistingBet={false}
            enteringResults={enteringResults}
            onSave={onSave}
            saveEnabled={false}
          />,
        );
      });
      expect(renderer.root.findAllByType(BetInput)).toHaveLength(
        enteringResults ? 2 : 1,
      );
      expect(renderer.root.findAllByType(BetInput)[0].props.items).toEqual(
        countries.choices,
      );
      expect(saveButton().props.isEnabled).toBe(false);
    },
  );
});
