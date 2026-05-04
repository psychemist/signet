"use client";

import { useCallback, useSyncExternalStore } from "react";

import {
  clearHolderIdentity,
  generateHolderIdentity,
  loadHolderIdentity,
  type HolderIdentity,
} from "@/lib/holderDid";

const listeners = new Set<() => void>();

function subscribe(onChange: () => void): () => void {
  listeners.add(onChange);
  return () => {
    listeners.delete(onChange);
  };
}

function notify(): void {
  for (const fn of listeners) fn();
}

function getSnapshot(): HolderIdentity | null {
  return loadHolderIdentity();
}

function getServerSnapshot(): HolderIdentity | null {
  // Holder identity lives in localStorage — never available during SSR.
  return null;
}

export function useHolderDid() {
  const identity = useSyncExternalStore(
    subscribe,
    getSnapshot,
    getServerSnapshot,
  );

  const regenerate = useCallback(() => {
    clearHolderIdentity();
    generateHolderIdentity();
    notify();
  }, []);

  const ensure = useCallback(() => {
    if (loadHolderIdentity() === null) {
      generateHolderIdentity();
      notify();
    }
  }, []);

  return {
    identity,
    /** True after first client render — `identity` reflects localStorage. */
    hydrated: typeof window !== "undefined",
    regenerate,
    ensure,
  };
}
