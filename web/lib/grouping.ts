/** F-002 河道氣泡：錨點靠近才合併；其餘以錯位軌道錯開（無線電河道 UI，2026-11-06）。 */

/** 氣泡固定內容寬（px，相對河道 plot 座標）；不是時長。 */
export const BUBBLE_W = 260;
/** 氣泡之間最小水平間隙（px），用於軌道錯位 */
export const BUBBLE_GAP = 12;
/** 同泳道錯位軌道數 */
export const TRACK_COUNT = 3;
/**
 * 錨點（started_at 對應 X）距離小於此值才合併為群組。
 * 遠小於氣泡寬：6 小時視窗下數十秒內的通聯會合併；放大到 15 分後錨點拉開即展開。
 */
export const MERGE_ANCHOR_PX = 28;

export type PlacedBlock<T> = { item: T; left: number; width: number };

export type BlockGroup<T> = {
  items: PlacedBlock<T>[];
  left: number;
  right: number;
};

/** 舊版甘特合併（寬度＝時長）；保留相容。 */
export const GROUP_GAP_PX = 8;

export function groupBlocks<T>(
  blocks: PlacedBlock<T>[],
  gapPx: number = GROUP_GAP_PX,
): BlockGroup<T>[] {
  const sorted = [...blocks].sort((a, b) => a.left - b.left);
  const groups: BlockGroup<T>[] = [];
  for (const b of sorted) {
    const last = groups[groups.length - 1];
    if (last && b.left - last.right < gapPx) {
      last.items.push(b);
      last.right = Math.max(last.right, b.left + b.width);
    } else {
      groups.push({ items: [b], left: b.left, right: b.left + b.width });
    }
  }
  return groups;
}

export type BubbleSingle<T> = {
  kind: "single";
  item: T;
  anchorX: number;
  left: number;
  width: number;
  track: number;
};

export type BubbleGroup<T> = {
  kind: "group";
  items: T[];
  anchorX: number;
  left: number;
  width: number;
  track: number;
};

export type BubbleNode<T> = BubbleSingle<T> | BubbleGroup<T>;

/**
 * 1) 依錨點距離 < mergePx 聚成群組（放大後錨點拉開即展開）。
 * 2) 群組／單筆再分配到 2–3 條錯位軌道，避免氣泡視覺重疊。
 */
export function layoutBubbles<T>(
  items: T[],
  anchorXOf: (item: T) => number,
  opts?: { width?: number; gap?: number; tracks?: number; mergePx?: number },
): BubbleNode<T>[] {
  const width = opts?.width ?? BUBBLE_W;
  const gap = opts?.gap ?? BUBBLE_GAP;
  const tracks = opts?.tracks ?? TRACK_COUNT;
  const mergePx = opts?.mergePx ?? MERGE_ANCHOR_PX;
  const half = width / 2;

  const sorted = [...items].sort((a, b) => anchorXOf(a) - anchorXOf(b));
  const clusters: T[][] = [];
  for (const item of sorted) {
    const x = anchorXOf(item);
    const last = clusters[clusters.length - 1];
    if (last && x - anchorXOf(last[last.length - 1]) < mergePx) {
      last.push(item);
    } else {
      clusters.push([item]);
    }
  }

  const nodes: BubbleNode<T>[] = [];
  const trackEnds = Array.from({ length: tracks }, () => Number.NEGATIVE_INFINITY);

  for (const cluster of clusters) {
    const anchorX = anchorXOf(cluster[0]);
    const left = anchorX - half;
    let best = -1;
    for (let t = 0; t < tracks; t++) {
      if (left >= trackEnds[t] + gap) {
        best = t;
        break;
      }
    }
    // 若所有軌道皆滿，仍放到重疊最少的軌道（視覺上可接受；群組已在上一步處理）
    if (best < 0) {
      best = 0;
      let minRight = trackEnds[0];
      for (let t = 1; t < tracks; t++) {
        if (trackEnds[t] < minRight) {
          minRight = trackEnds[t];
          best = t;
        }
      }
    }
    trackEnds[best] = left + width;
    if (cluster.length === 1) {
      nodes.push({
        kind: "single",
        item: cluster[0],
        anchorX,
        left,
        width,
        track: best,
      });
    } else {
      nodes.push({
        kind: "group",
        items: cluster,
        anchorX,
        left,
        width,
        track: best,
      });
    }
  }

  return nodes;
}
