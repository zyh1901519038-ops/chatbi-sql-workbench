import { useCallback, useMemo, useState } from "react";

/**
 * BYOK credentials held strictly in React in-memory state.
 * Never persisted to localStorage, sessionStorage, or cookies — cleared on page reload.
 */
export interface ByokConfig {
  apiKey: string;
  baseUrl: string;
  model: string;
}

const EMPTY_BYOK: ByokConfig = {
  apiKey: "",
  baseUrl: "",
  model: "",
};

export function useByok() {
  const [config, setConfig] = useState<ByokConfig>(EMPTY_BYOK);

  const isConfigured = config.apiKey.trim().length > 0;

  const saveConfig = useCallback((next: ByokConfig) => {
    setConfig({
      apiKey: next.apiKey.trim(),
      baseUrl: next.baseUrl.trim(),
      model: next.model.trim(),
    });
  }, []);

  const clearConfig = useCallback(() => {
    setConfig(EMPTY_BYOK);
  }, []);

  const requestPayload = useMemo(
    () => ({
      byok_api_key: config.apiKey.trim() || null,
      byok_base_url: config.baseUrl.trim() || null,
      byok_model: config.model.trim() || null,
    }),
    [config],
  );

  return {
    config,
    isConfigured,
    saveConfig,
    clearConfig,
    requestPayload,
  };
}
