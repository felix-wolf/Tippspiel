import React from "react";
import { act, create, ReactTestRenderer } from "react-test-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BetPlacer } from "../src/components/domain/BetPlacer";
import { BettingPreparation, Event } from "../src/models/Event";
import { EventType } from "../src/models/EventType";
import { NetworkHelper } from "../src/models/NetworkHelper";

let renderer: ReactTestRenderer | undefined;

beforeEach(() => {
  vi.useFakeTimers();
  // The renderer needs only the document's click-listener API; search and
  // selection still run through the real BetInput and autocomplete components.
  vi.stubGlobal("document", new EventTarget());
});

afterEach(() => {
  if (renderer) act(() => renderer!.unmount());
  renderer = undefined;
  vi.clearAllTimers();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function input(place: number) {
  return renderer!.root.findByProps({
    "data-test": "search-input",
    placeholder: `Platz ${place}`,
  });
}

function selectSearchResult(place: number, name: string) {
  act(() => input(place).props.onChange({ target: { value: name } }));
  act(() => vi.advanceTimersByTime(200));
  const result = renderer!.root
    .findAllByProps({ "data-test": "result" })
    .find((result) => result.findByProps({ title: name }));
  expect(result, `search result for ${name}`).toBeDefined();
  act(() => result!.props.onMouseDown({ button: 0, preventDefault: vi.fn() }));
}

describe("bet placement search selections", () => {
  it.each([
    {
      bettingOn: "athletes",
      choices: [
        { id: "athlete-1", name: "Julia Simon" },
        { id: "athlete-2", name: "Franziska Preuss" },
      ],
    },
    {
      bettingOn: "countries",
      choices: [
        { id: "FRA", name: "France" },
        { id: "GER", name: "Germany" },
      ],
    },
  ])(
    "keeps the first $bettingOn selection when selecting the second search result",
    async ({ bettingOn, choices }) => {
      const preparation: BettingPreparation = {
        choices,
        start_list: {
          status: "available",
          participant_ids: choices.map((choice) => choice.id),
          entries: [],
          message: null,
        },
      };
      vi.spyOn(NetworkHelper, "post").mockImplementation(
        async (_url, builder) => builder(preparation),
      );
      const event = new Event(
        "race",
        "Race",
        "game",
        new EventType("type", "Race", "Race", "biathlon", bettingOn),
        "2027-01-01",
        2,
        5,
        false,
        [],
        [],
        [],
      );
      await act(async () => {
        renderer = create(
          <BetPlacer event={event} enteringResults={false} onSave={vi.fn()} />,
        );
      });

      selectSearchResult(1, choices[0].name);
      expect(input(1).props.value).toBe(choices[0].name);

      selectSearchResult(2, choices[1].name);
      expect(input(2).props.value).toBe(choices[1].name);
      expect(input(1).props.value).toBe(choices[0].name);
    },
  );
});
