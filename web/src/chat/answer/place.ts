// Which answer something stands in: a widget knows by it where its ticks are kept and which chat its words go to.
import { createContext } from "react";

export type Place = { sessionId: string; messageId: string };
export const AnswerPlace = createContext<Place | null>(null);
