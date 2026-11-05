/** F-002 混合式群組：同泳道相鄰區塊間隔 < N 像素時合併（TK-27）。 */

/** 合併門檻（像素，以 SVG viewBox 座標計）；隨縮放的重新計算由 TK-28 接手。 */
export const GROUP_GAP_PX = 8;

export type PlacedBlock<T> = { item: T; left: number; width: number };

export type BlockGroup<T> = {
  /** 第一筆的 key，供 React key／testid 用 */
  items: PlacedBlock<T>[];
  left: number;
  right: number;
};

/**
 * 依 left 排序後線性掃描：與目前群組右緣的間隔 < gapPx 即併入（重疊視為間隔負值）。
 * 回傳的群組 items.length === 1 代表單筆，呼叫端照單筆區塊畫。
 */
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
