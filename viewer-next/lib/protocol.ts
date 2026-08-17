/** Studio Event Protocol — the ONLY contract with the orchestrator.
 *  Mirror of engine/events.py. Consumers must ignore unknown event types. */

export interface StudioEvent {
  event_id: string;
  timestamp: string;
  project_id: string;
  scenario_id: string;
  pipeline_id: string;
  agent_id: string;
  type: string;
  payload: Record<string, unknown>;
}

export const ROLE_EMOJI: Record<string, string> = {
  brand_strategist: "🧠", brand_designer: "🎨", game_designer: "📐",
  game_developer: "👨‍💻", landing_developer: "🌐", ugc_director: "🎬",
  storyboarder: "🖼️", prompt_engineer: "✍️", critic: "🧐",
  creative_director: "🧑‍💼", art_director: "🎨", developer: "👨‍💻",
  marketer: "📈", knowledge_service: "📚", human: "🙋",
};

export const TOOL_STATION: Record<string, string> = {
  graphify: "library", verify: "workstation",
  image_generation: "media_desk", video: "media_desk",
};

export function parseEvent(raw: string): StudioEvent | null {
  try {
    const e = JSON.parse(raw);
    return typeof e?.type === "string" ? (e as StudioEvent) : null;
  } catch {
    return null;
  }
}
