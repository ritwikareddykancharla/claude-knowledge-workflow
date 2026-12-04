import { expect, test } from '@playwright/test';

test.describe('Enterprise Knowledge Workflow E2E', () => {
  test('authenticates, toggles AWS Bedrock provider, streams SSE pipeline, and highlights cited spans', async ({
    page,
  }) => {
    await page.goto('/');

    // 1. Authenticate with demo analyst JWT credentials
    await expect(page.getByRole('heading', { name: 'Claude Audit Studio' })).toBeVisible();
    await page.getByTestId('auth-submit-btn').click();

    // 2. Verify preloaded enterprise multi-document packets load
    await expect(page.getByTestId('run-workflow-btn')).toBeVisible();
    await expect(page.getByTestId('document-viewer')).toBeVisible();

    // 3. Switch live LLM provider to AWS Bedrock with Prompt Caching enabled
    await page.getByTestId('provider-bedrock').click();
    await expect(page.getByTestId('prompt-caching-toggle')).toBeChecked();

    // 4. Execute autonomous 4-stage workflow & observe SSE pipeline completion
    await page.getByTestId('run-workflow-btn').click();

    await expect(page.getByTestId('stage-output')).toHaveAttribute('data-state', 'done', {
      timeout: 15_000,
    });
    await expect(page.getByTestId('sse-event-log')).toContainText('workflow_completed');
    await expect(page.getByTestId('audit-results-pane')).toBeVisible();

    // 5. Click first contradiction citation and verify exact span highlight in source document viewer
    const firstCiteBtn = page.locator('[data-testid^="cite-btn-CTR-"]').first();
    await expect(firstCiteBtn).toBeVisible();
    await firstCiteBtn.click();

    await expect(page.getByTestId('active-span-badge')).toBeVisible();
    await expect(page.getByTestId('highlighted-span')).toBeVisible();

    // 6. Reload page and verify persisted workflow state restores cleanly from DB
    await page.reload();
    await expect(page.getByTestId('stage-output')).toHaveAttribute('data-state', 'done', {
      timeout: 10_000,
    });
    await expect(page.getByTestId('audit-results-pane')).toBeVisible();
  });
});
