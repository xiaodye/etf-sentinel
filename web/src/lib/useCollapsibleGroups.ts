import { useCallback, useMemo, useState } from "react";
import type { DisplayGroupKey } from "./groups";

export function useCollapsibleGroups(groupKeys: readonly DisplayGroupKey[]) {
  const [collapsedGroups, setCollapsedGroups] = useState<Set<DisplayGroupKey>>(() => new Set());

  const allCollapsed = useMemo(
    () => groupKeys.length > 0 && groupKeys.every((key) => collapsedGroups.has(key)),
    [groupKeys, collapsedGroups]
  );

  const expandGroup = useCallback((groupKey: DisplayGroupKey) => {
    setCollapsedGroups((prev) => {
      if (!prev.has(groupKey)) return prev;
      const next = new Set(prev);
      next.delete(groupKey);
      return next;
    });
  }, []);

  const toggleGroup = useCallback((groupKey: DisplayGroupKey) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(groupKey)) {
        next.delete(groupKey);
      } else {
        next.add(groupKey);
      }
      return next;
    });
  }, []);

  const toggleAllGroups = useCallback(() => {
    setCollapsedGroups((prev) => {
      const currentlyAllCollapsed =
        groupKeys.length > 0 && groupKeys.every((key) => prev.has(key));
      return currentlyAllCollapsed ? new Set() : new Set(groupKeys);
    });
  }, [groupKeys]);

  return {
    collapsedGroups,
    allCollapsed,
    expandGroup,
    toggleGroup,
    toggleAllGroups,
  };
}
