import { existsSync, readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";

import punishments from "./punishments.json";

interface HistoryRecord {
  currentName: string;
  pastNames?: string[];
}

interface Member {
  name: string;
  uuid: string;
  pastNames?: string[];
}

const historyPath = resolve("src/data/player_history.json");
const playerdataDir = resolve("src/data/playerdata");
const serverPlayersPath = resolve("src/data/server_players.json");
const legacyJoinsPath = resolve("src/data/legacy_joins.json");
const playerStatsPath = resolve("src/data/player_stats.json");

const historyMap = new Map<string, HistoryRecord>();
if (existsSync(historyPath)) {
  try {
    const raw: Record<string, HistoryRecord> = JSON.parse(
      readFileSync(historyPath, "utf8"),
    );
    for (const [id, record] of Object.entries(raw)) {
      historyMap.set(id, record);
      historyMap.set(id.replace(/-/g, ""), record);
    }
  } catch {}
}

const members: Member[] = [];
const seen = new Set<string>();

function addMember(uuid: string, target: Member[], fallbackName?: string) {
  const cleanUuid = uuid.replace(/-/g, "");
  if (seen.has(uuid) || seen.has(cleanUuid)) return;
  seen.add(uuid);
  seen.add(cleanUuid);
  const hist = historyMap.get(uuid) || historyMap.get(cleanUuid);
  const name = hist?.currentName || fallbackName || uuid.slice(0, 8);
  const cleanPast = hist?.pastNames?.filter(
    (p) => p.toLowerCase() !== name.toLowerCase(),
  );
  const pastNames = cleanPast?.length ? cleanPast : undefined;
  target.push({ name, uuid, pastNames });
}

if (existsSync(serverPlayersPath)) {
  try {
    const uuids: string[] = JSON.parse(readFileSync(serverPlayersPath, "utf8"));
    for (const uuid of uuids) addMember(uuid, members);
  } catch {}
} else if (existsSync(playerdataDir)) {
  for (const file of readdirSync(playerdataDir)) {
    if (file.endsWith(".dat") && !file.includes("_old")) {
      addMember(file.replace(".dat", ""), members);
    }
  }
}

const punishedSet = new Set(
  punishments.map((p) => p.uuid.replace(/-/g, "")),
);

for (const extraPath of [legacyJoinsPath, playerStatsPath]) {
  if (!existsSync(extraPath)) continue;
  try {
    const data = JSON.parse(readFileSync(extraPath, "utf8"));
    for (const uuid of Object.keys(data)) {
      const cleanUuid = uuid.replace(/-/g, "");
      if (!punishedSet.has(cleanUuid) && historyMap.has(cleanUuid)) {
        addMember(uuid, members);
      }
    }
  } catch {}
}

const allMembers: Member[] = [...members];

for (const punished of punishments) {
  addMember(punished.uuid, allMembers, punished.name);
}

members.sort((a, b) =>
  a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
);
allMembers.sort((a, b) =>
  a.name.localeCompare(b.name, undefined, { sensitivity: "base" }),
);

export const getMembers = () => members;
export const getAllMembers = () => allMembers;
