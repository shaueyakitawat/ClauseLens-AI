import { useCallback, useEffect, useState } from 'react';
import { extractApiError, fetchDefaultPlaybook, fetchHealth } from '@/services/api';
import type { HealthResponse, Playbook } from '@/types/api';

export interface BackendStatusState {
  loading: boolean;
  connected: boolean;
  health: HealthResponse | null;
  playbook: Playbook | null;
  error: string | null;
  refresh: () => Promise<void>;
  refreshHealth: () => Promise<void>;
}

/**
 * Tracks backend connectivity independently of playbook or review-specific errors.
 * All returned callbacks have stable references so consumers never enter effect loops.
 */
export function useBackendStatus(): BackendStatusState {
  const [loading, setLoading] = useState(true);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [playbook, setPlaybook] = useState<Playbook | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refreshHealth = useCallback(async () => {
    try {
      const healthData = await fetchHealth();
      setHealth(healthData);
      setError(null);
    } catch (err) {
      setHealth(null);
      setError(extractApiError(err));
    }
  }, []);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);

    try {
      const healthData = await fetchHealth();
      setHealth(healthData);
    } catch (err) {
      setHealth(null);
      setError(extractApiError(err));
      setLoading(false);
      return;
    }

    // Playbook failure must NOT mark a healthy backend as offline.
    try {
      const playbookData = await fetchDefaultPlaybook();
      setPlaybook(playbookData);
    } catch {
      // Keep existing playbook or leave null; health remains connected.
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return {
    loading,
    connected: Boolean(health && health.status === 'ok'),
    health,
    playbook,
    error,
    refresh,
    refreshHealth,
  };
}
