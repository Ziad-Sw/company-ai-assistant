import type { ChatSource } from "../api/chat";

export type GroupedSource = {
  key: string;
  docId: string;
  docTitle: string;
  version: string;
  chunkCount: number;
  sections: string[];
};

function isRecord(candidate: unknown): candidate is Record<string, unknown> {
  return typeof candidate === "object" && candidate !== null && !Array.isArray(candidate);
}

function sectionLabels(section: unknown): string[] {
  if (typeof section === "string") {
    const label = section.trim();
    return label ? [label] : [];
  }
  if (Array.isArray(section)) {
    return section.flatMap((value) => (typeof value === "string" ? sectionLabels(value) : []));
  }
  if (isRecord(section)) {
    return Object.values(section).flatMap((value) => sectionLabels(value));
  }
  return [];
}

/**
 * One source chip per document identity + version. The backend emits one entry
 * per retrieved chunk, so chunk ids must not define the group identity.
 */
export function groupSources(sources: ChatSource[] | null): GroupedSource[] {
  const groups = new Map<string, GroupedSource>();
  for (const source of sources ?? []) {
    const key = JSON.stringify([source.doc_id, source.version]);
    let group = groups.get(key);
    if (!group) {
      group = {
        key,
        docId: source.doc_id,
        docTitle: source.doc_title,
        version: source.version,
        chunkCount: 0,
        sections: [],
      };
      groups.set(key, group);
    }
    group.chunkCount += 1;
    for (const label of sectionLabels(source.section)) {
      if (!group.sections.includes(label)) group.sections.push(label);
    }
  }
  return [...groups.values()];
}
