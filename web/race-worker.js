import { evaluateRace } from "./race-decision.js";

self.onmessage = ({ data }) => {
  try {
    const result = evaluateRace(data.conditions, data.options);
    self.postMessage({ id: data.id, result });
  } catch (error) {
    self.postMessage({ id: data.id, error: error.message });
  }
};
