import { useEffect, useState } from "react";
import { BettingPreparation, Event } from "../../models/Event";

type PreparationState = {
  eventId: string;
  data?: BettingPreparation;
  error?: string;
};

export function useBettingPreparation(eventId: string) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<PreparationState>({ eventId });

  useEffect(() => {
    let active = true;
    setState({ eventId });
    Event.prepareBetting(eventId).then(
      (data) => {
        if (active) setState({ eventId, data });
      },
      () => {
        if (active)
          setState({
            eventId,
            error:
              "Die Auswahl konnte nicht geladen werden. Bitte versuche es erneut.",
          });
      },
    );
    return () => {
      active = false;
    };
  }, [eventId, attempt]);

  const current = state.eventId === eventId ? state : { eventId };
  return {
    data: current.data,
    error: current.error,
    loading: !current.data && !current.error,
    retry: () => {
      setState({ eventId });
      setAttempt((value) => value + 1);
    },
  };
}
