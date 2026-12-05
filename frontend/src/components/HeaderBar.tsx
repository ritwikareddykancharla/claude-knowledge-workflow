import type { ProviderConfig, ProviderName, UserOut } from '../types/api';

interface HeaderBarProps {
  user: UserOut;
  providerConfig: ProviderConfig | null;
  selectedProvider: ProviderName;
  promptCaching: boolean;
  demoMode: boolean;
  onSelectProvider: (provider: ProviderName) => void;
  onTogglePromptCaching: (enabled: boolean) => void;
  onLogout: () => void;
}

export function HeaderBar({
  user,
  providerConfig,
  selectedProvider,
  promptCaching,
  demoMode,
  onSelectProvider,
  onTogglePromptCaching,
  onLogout,
}: HeaderBarProps) {
  const activeModel =
    selectedProvider === 'bedrock'
      ? providerConfig?.bedrock_model_id || 'us.anthropic.claude-sonnet-4-20250514-v1:0'
      : providerConfig?.anthropic_model || 'claude-sonnet-4-20250514';

  const isLive =
    selectedProvider === 'bedrock'
      ? Boolean(providerConfig?.bedrock_live_configured)
      : Boolean(providerConfig?.anthropic_live_configured);

  return (
    <header className="header-bar">
      <div className="header-brand">
        <div className="brand-mark">CK</div>
        <div>
          <div className="brand-title">
            Claude Enterprise Knowledge &amp; Workflow Studio
            {demoMode && (
              <span className="demo-mode-badge" data-testid="demo-mode-badge">
                Live Interactive Demo Mode — Connect local FastAPI for live API keys
              </span>
            )}
          </div>
          <div className="brand-sub">
            Model: {activeModel} | Mode:{' '}
            {isLive
              ? 'Live Cloud API'
              : demoMode
                ? 'Browser Interactive Demo Engine (100% Verbatim Span Gate)'
                : 'Offline Deterministic Engine'}
          </div>
        </div>
      </div>

      <div className="header-controls">
        <div className="segmented" role="group" aria-label="LLM Provider Switcher">
          <button
            type="button"
            data-testid="provider-anthropic"
            className={selectedProvider === 'anthropic' ? 'active-anthropic' : ''}
            onClick={() => onSelectProvider('anthropic')}
          >
            Anthropic API
          </button>
          <button
            type="button"
            data-testid="provider-bedrock"
            className={selectedProvider === 'bedrock' ? 'active-bedrock' : ''}
            onClick={() => onSelectProvider('bedrock')}
          >
            AWS Bedrock
          </button>
        </div>

        <label className="cache-toggle">
          <input
            type="checkbox"
            data-testid="prompt-caching-toggle"
            checked={promptCaching}
            onChange={(e) => onTogglePromptCaching(e.target.checked)}
          />
          <span>Prompt Caching ({promptCaching ? 'ON' : 'OFF'})</span>
        </label>

        <div className="user-pill">
          <span>{user.full_name}</span>
          <button type="button" className="btn btn-dark" onClick={onLogout}>
            Sign Out
          </button>
        </div>
      </div>
    </header>
  );
}
