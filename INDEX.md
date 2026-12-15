# INDEX

Map of the code for people and agents: read this first, then open only the files you need.
Regenerate after adding, removing or renaming files: `python scripts/make_index.py . docs/index_purposes.tsv`; keep one-line purposes current.

## Layer graph (arrow = imports, count = file-level imports)

```
api -> domain  (35)
api -> infra  (15)
api -> shared  (1)
infra -> domain  (24)
ml -> domain  (2)
scripts -> desktop  (1)
scripts -> domain  (3)
scripts -> infra  (7)
scripts -> ml  (3)
tests -> api  (12)
tests -> domain  (17)
tests -> infra  (26)
tests -> ml  (30)
```

## Files

### deploy/dex

- `deploy/dex/config.yaml`: Configures the local Dex issuer, test OIDC client and bcrypt-backed user for the Compose test service.

### frontend/src

- `frontend/src/App.tsx`: Configures the main React application routes, layout shell, and page composition.
  - uses: `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AuditPage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/Charts.tsx`, `frontend/src/components/CustomersPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/GraphExplorerPage.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/InfoPages.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/Kpis.tsx`, `frontend/src/components/LandingPage.tsx`, `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/LedgerPanels.tsx`, `frontend/src/components/Notice.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/ScopeContext.tsx`, `frontend/src/components/SettingsPage.tsx`, `frontend/src/components/Sidebar.tsx`, `frontend/src/components/SignInPage.tsx`, `frontend/src/components/TransactionsPage.tsx`, `frontend/src/components/WorkspaceLoadingPage.tsx`, `frontend/src/data/mock.ts`, `frontend/src/data/queue.ts`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/authApi.ts`, `frontend/src/lib/records.ts`, `frontend/src/lib/scope.ts`, `frontend/src/lib/session.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/main.tsx`
- `frontend/src/main.tsx`: Initializes the theme and mounts the React application into the DOM.
  - uses: `frontend/src/App.tsx`, `frontend/src/lib/theme.ts`
- `frontend/src/routes.ts`: Route paths and link builders shared by every page.
  - used by: `frontend/src/App.tsx`, `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AlertsTable.tsx`, `frontend/src/components/AuditPage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/Charts.tsx`, `frontend/src/components/CustomersPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/InfoPages.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/LandingPage.tsx`, `frontend/src/components/LedgerPanels.tsx`, `frontend/src/components/Panels.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/SettingsPage.tsx`, `frontend/src/components/Sidebar.tsx`, `frontend/src/components/TransactionsPage.tsx`, `frontend/src/components/WorkspaceLoadingPage.tsx`

### frontend/src/components

- `frontend/src/components/AlertQueuePage.tsx`: Renders the alert queue page with filtering, tabs, and bulk actions.
  - uses: `frontend/src/components/Header.tsx`, `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/Notice.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/ScopeContext.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/data/types.ts`, `frontend/src/lib/alerts.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/format.ts`, `frontend/src/lib/queue.ts`, `frontend/src/lib/scope.ts`, `frontend/src/lib/session.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/AlertsTable.tsx`: Renders a paginated table of recent alerts filtered by workspace scope.
  - uses: `frontend/src/components/Notice.tsx`, `frontend/src/components/ScopeContext.tsx`, `frontend/src/data/types.ts`, `frontend/src/lib/alerts.ts`, `frontend/src/lib/format.ts`, `frontend/src/lib/scope.ts`, `frontend/src/routes.ts`
- `frontend/src/components/AuditPage.tsx`: Displays the searchable, filterable audit log with hash-chain verification.
  - uses: `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/lib/auditApi.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/CasesPage.tsx`: Renders the escalated cases queue with filtering, tabs, and workload stats.
  - uses: `frontend/src/components/Header.tsx`, `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/Notice.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/ScopeContext.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/data/types.ts`, `frontend/src/lib/alerts.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/queue.ts`, `frontend/src/lib/scope.ts`, `frontend/src/lib/session.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/Charts.tsx`: Renders dashboard risk trend and monitoring charts using Recharts.
  - uses: `frontend/src/data/types.ts`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/format.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/CustomersPage.tsx`: Displays the customer risk directory backed by the ledger API.
  - uses: `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/DetailPages.tsx`: Renders detail views for alerts, cases, audit events, reports, and rules.
  - uses: `frontend/src/components/GovernanceParts.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/data/ops.ts`, `frontend/src/data/queue.ts`, `frontend/src/data/types.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/auditApi.ts`, `frontend/src/lib/governanceApi.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/lib/queue.ts`, `frontend/src/lib/records.ts`, `frontend/src/lib/session.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/GovernanceParts.tsx`: Shared loading, save feedback and form controls for the Rules and SAR registers.
  - uses: `frontend/src/components/Notice.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/components/DetailPages.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`
- `frontend/src/components/GraphExplorerPage.tsx`: Provides an interactive Cypher and natural-language transaction graph explorer.
  - uses: `frontend/src/lib/forceLayout.ts`, `frontend/src/lib/graphApi.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/Header.tsx`: Renders the top workspace header with filters, search, theme toggle, and notifications.
  - uses: `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/ScopeContext.tsx`, `frontend/src/components/useTheme.ts`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/lib/scope.ts`, `frontend/src/lib/theme.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/InfoPages.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/LedgerPanels.tsx`
- `frontend/src/components/InfoPages.tsx`: Renders read-only informational pages for access requests, policies, schedules, and support.
  - uses: `frontend/src/components/Header.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/data/ops.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/InsightPages.tsx`: Renders notifications, risk trend, risk map, and typology insight pages.
  - uses: `frontend/src/components/Header.tsx`, `frontend/src/components/LedgerPanels.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/data/ops.ts`, `frontend/src/data/queue.ts`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/lib/records.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/InvestigatorsPage.tsx`: Displays investigator team workload, metrics, and case assignment queues.
  - uses: `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/Notice.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/components/useTable.ts`, `frontend/src/data/ops.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/authApi.ts`, `frontend/src/lib/format.ts`, `frontend/src/lib/investigatorsApi.ts`, `frontend/src/lib/ops.ts`, `frontend/src/lib/queue.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/Kpis.tsx`: Renders key performance indicator cards with delta indicators.
  - uses: `frontend/src/components/LedgerPanels.tsx`, `frontend/src/data/types.ts`, `frontend/src/lib/format.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/LandingPage.tsx`: Renders the public marketing landing page for Vigilia AML.
  - uses: `frontend/src/components/Logo.tsx`, `frontend/src/components/TransactionGraph.tsx`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/LedgerMeta.tsx`: Shows ledger metadata such as data range and refresh time on ledger-backed pages.
  - uses: `frontend/src/components/useLedger.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/analyticsApi.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/LedgerPanels.tsx`
- `frontend/src/components/LedgerPanels.tsx`: Overview and insight panels and hooks that load dashboard and risk-trend data from the analytics API.
  - uses: `frontend/src/components/Header.tsx`, `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/ScopeContext.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/auditApi.ts`, `frontend/src/lib/format.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/Kpis.tsx`
- `frontend/src/components/LedgerParts.tsx`: Provides shared cursor pagination, error notices, and placeholder UI components.
  - uses: `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/components/AuditPage.tsx`, `frontend/src/components/CustomersPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/LedgerPanels.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/TransactionsPage.tsx`
- `frontend/src/components/Logo.tsx`: Renders the Vigilia AML SVG logo mark and wordmark.
  - used by: `frontend/src/components/LandingPage.tsx`, `frontend/src/components/Sidebar.tsx`, `frontend/src/components/SignInPage.tsx`
- `frontend/src/components/MfaPanel.tsx`: Shows authenticator status, enrolment, confirmation and one-time recovery codes.
  - uses: `frontend/src/components/OpsParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/lib/authApi.ts`, `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/SignInPage.tsx`
- `frontend/src/components/Notice.tsx`: App-wide toast: NoticeProvider, useNotice to show a short message after a button click, useExport to download rows as CSV and confirm it.
  - uses: `frontend/src/lib/csv.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AlertsTable.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/GovernanceParts.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/SettingsPage.tsx`
- `frontend/src/components/OpsParts.tsx`: Provides shared UI building blocks for operations, governance, and account pages.
  - uses: `frontend/src/components/QueueParts.tsx`, `frontend/src/data/ops.ts`
  - used by: `frontend/src/components/AuditPage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/CustomersPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/InfoPages.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/LedgerPanels.tsx`, `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/MfaPanel.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/SettingsPage.tsx`, `frontend/src/components/SignInPage.tsx`, `frontend/src/components/TransactionsPage.tsx`
- `frontend/src/components/Panels.tsx`: Renders typology breakdown and geographic risk dashboard panels.
  - uses: `frontend/src/data/types.ts`, `frontend/src/lib/format.ts`, `frontend/src/routes.ts`
- `frontend/src/components/ProfilePage.tsx`: Displays the signed-in profile, permissions, sessions, authenticator setup and preferences.
  - uses: `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/MfaPanel.tsx`, `frontend/src/components/Notice.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/components/useTheme.ts`, `frontend/src/data/ops.ts`, `frontend/src/lib/authApi.ts`, `frontend/src/lib/format.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/lib/ops.ts`, `frontend/src/lib/session.ts`, `frontend/src/lib/theme.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/QueueParts.tsx`: Provides shared stat cards, tabs, pills, and bulk action controls for queues.
  - uses: `frontend/src/components/useLedger.ts`, `frontend/src/lib/alerts.ts`, `frontend/src/lib/alertsApi.ts`
  - used by: `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AuditPage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/CustomersPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/InfoPages.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/TransactionsPage.tsx`
- `frontend/src/components/ReportsPage.tsx`: Shows the live SAR register and creates or edits SARs linked to source alerts.
  - uses: `frontend/src/components/GovernanceParts.tsx`, `frontend/src/components/Notice.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/components/useTable.ts`, `frontend/src/lib/governanceApi.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/lib/queue.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/DetailPages.tsx`
- `frontend/src/components/RulesPage.tsx`: Shows the live detection rule library, alert counts and metadata editors.
  - uses: `frontend/src/components/GovernanceParts.tsx`, `frontend/src/components/Notice.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/components/useTable.ts`, `frontend/src/lib/governanceApi.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/lib/queue.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/DetailPages.tsx`
- `frontend/src/components/ScopeContext.tsx`: Provides React context for persisting workspace filter scope across pages.
  - uses: `frontend/src/lib/scope.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AlertsTable.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/LedgerPanels.tsx`
- `frontend/src/components/SettingsPage.tsx`: Renders workspace administration settings for general, security, notifications, and audit.
  - uses: `frontend/src/components/Notice.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/data/ops.ts`, `frontend/src/lib/ops.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/Sidebar.tsx`: Renders the main navigation sidebar with workspace, management, and admin links.
  - uses: `frontend/src/components/Logo.tsx`, `frontend/src/lib/format.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/SignInPage.tsx`: Renders password, SSO and two-factor sign-in and gates workspace access.
  - uses: `frontend/src/components/Logo.tsx`, `frontend/src/components/MfaPanel.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/lib/authApi.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/lib/session.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/TransactionGraph.tsx`: Renders an interactive SVG and HTML node relationship graph for transactions.
  - uses: `frontend/src/data/graph.ts`, `frontend/src/lib/graph.ts`
  - used by: `frontend/src/components/LandingPage.tsx`
- `frontend/src/components/TransactionsPage.tsx`: Displays the transaction monitoring ledger table, filters, and summary metrics.
  - uses: `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/components/useLedger.ts`: Provides React hooks for aborted API requests and cursor-based pagination.
  - uses: `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AuditPage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/CustomersPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/GovernanceParts.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/LedgerPanels.tsx`, `frontend/src/components/MfaPanel.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/SignInPage.tsx`, `frontend/src/components/TransactionsPage.tsx`
- `frontend/src/components/useTable.ts`: Provides a React hook for table tabs, search, filtering, sorting, and selection.
  - uses: `frontend/src/lib/alerts.ts`, `frontend/src/lib/ops.ts`, `frontend/src/lib/queue.ts`
  - used by: `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`
- `frontend/src/components/useTheme.ts`: Provides a React hook to read and update the application theme preference.
  - uses: `frontend/src/lib/theme.ts`
  - used by: `frontend/src/components/Header.tsx`, `frontend/src/components/ProfilePage.tsx`
- `frontend/src/components/WorkspaceLoadingPage.tsx`: Displays the workspace connection progress steps and navigation guide while loading.
  - uses: `frontend/src/lib/ops.ts`, `frontend/src/routes.ts`
  - used by: `frontend/src/App.tsx`

### frontend/src/data

- `frontend/src/data/graph.ts`: Defines mock nodes and edges for the transaction graph explorer.
  - used by: `frontend/src/components/TransactionGraph.tsx`
- `frontend/src/data/mock.ts`: Provides mock dashboard metrics, trends, and alerts data.
  - uses: `frontend/src/data/types.ts`
  - used by: `frontend/src/App.tsx`
- `frontend/src/data/ops.ts`: Provides mock operational data for transactions, customers, reports, and rules.
  - uses: `frontend/src/data/types.ts`
  - used by: `frontend/src/components/DetailPages.tsx`, `frontend/src/components/InfoPages.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/OpsParts.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/SettingsPage.tsx`, `frontend/src/lib/records.ts`
- `frontend/src/data/queue.ts`: Provides mock data for the alert queue and cases pages.
  - uses: `frontend/src/data/types.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/InsightPages.tsx`
- `frontend/src/data/types.ts`: Defines TypeScript interfaces for dashboard KPIs, alerts, and summary data.
  - used by: `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AlertsTable.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/Charts.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/Kpis.tsx`, `frontend/src/components/Panels.tsx`, `frontend/src/data/mock.ts`, `frontend/src/data/ops.ts`, `frontend/src/data/queue.ts`, `frontend/src/lib/alerts.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/investigatorsApi.ts`, `frontend/src/lib/queue.ts`, `frontend/src/lib/records.ts`, `frontend/src/lib/scope.ts`

### frontend/src/lib

- `frontend/src/lib/alerts.ts`: Provides pure helper functions for filtering and paginating alert lists.
  - uses: `frontend/src/data/types.ts`
  - used by: `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AlertsTable.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/components/useTable.ts`
- `frontend/src/lib/alertsApi.ts`: Defines TypeScript types and API helpers for alert endpoints.
  - uses: `frontend/src/data/types.ts`, `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/QueueParts.tsx`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/governanceApi.ts`, `frontend/src/lib/investigatorsApi.ts`
- `frontend/src/lib/analyticsApi.ts`: Typed client for the /v1/analytics dashboard, risk trend, jurisdiction and search endpoints.
  - uses: `frontend/src/data/types.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/ledgerApi.ts`, `frontend/src/lib/scope.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/Charts.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/LedgerMeta.tsx`, `frontend/src/components/LedgerPanels.tsx`
- `frontend/src/lib/auditApi.ts`: Provides read-only API types and client functions for audit log endpoints.
  - uses: `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/components/AuditPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/LedgerPanels.tsx`
- `frontend/src/lib/authApi.ts`: Provides API client functions for sign-in, sign-out, authenticator setup, profile and sessions.
  - uses: `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/MfaPanel.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/SignInPage.tsx`, `frontend/src/lib/session.ts`
- `frontend/src/lib/csv.ts`: Turns table rows into CSV text and downloads it as a dated vigilia-<name>.csv file.
  - used by: `frontend/src/components/Notice.tsx`
- `frontend/src/lib/forceLayout.ts`: Computes deterministic force-directed graph node coordinates using Fruchterman-Reingold layout.
  - used by: `frontend/src/components/GraphExplorerPage.tsx`
- `frontend/src/lib/format.ts`: Provides pure formatting helpers for currency, deltas, percentages, risk bands, and initials.
  - used by: `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AlertsTable.tsx`, `frontend/src/components/Charts.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/Kpis.tsx`, `frontend/src/components/LedgerPanels.tsx`, `frontend/src/components/Panels.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/Sidebar.tsx`
- `frontend/src/lib/governanceApi.ts`: Typed client for rule metadata and SAR records.
  - uses: `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/components/DetailPages.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`
- `frontend/src/lib/graph.ts`: Computes edge connection points and percentage coordinates for the transaction graph.
  - used by: `frontend/src/components/TransactionGraph.tsx`
- `frontend/src/lib/graphApi.ts`: Provides API client functions and error types for the graph explorer endpoints.
  - used by: `frontend/src/components/GraphExplorerPage.tsx`
- `frontend/src/lib/investigatorsApi.ts`: Typed client and row-mapping helpers for the /v1/investigators endpoints.
  - uses: `frontend/src/data/types.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/components/InvestigatorsPage.tsx`
- `frontend/src/lib/ledgerApi.ts`: Defines ledger API types, constants, and shared request helpers.
  - used by: `frontend/src/components/AuditPage.tsx`, `frontend/src/components/CustomersPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/GovernanceParts.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/InsightPages.tsx`, `frontend/src/components/LedgerPanels.tsx`, `frontend/src/components/LedgerParts.tsx`, `frontend/src/components/MfaPanel.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/SignInPage.tsx`, `frontend/src/components/TransactionsPage.tsx`, `frontend/src/components/useLedger.ts`, `frontend/src/lib/alertsApi.ts`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/auditApi.ts`, `frontend/src/lib/authApi.ts`, `frontend/src/lib/governanceApi.ts`, `frontend/src/lib/investigatorsApi.ts`, `frontend/src/lib/session.ts`
- `frontend/src/lib/ops.ts`: Provides pure helper functions for date sorting, dirty checking, and capacity tones.
  - used by: `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/SettingsPage.tsx`, `frontend/src/components/WorkspaceLoadingPage.tsx`, `frontend/src/components/useTable.ts`
- `frontend/src/lib/queue.ts`: Provides pure helpers for searching, filtering, ranking, and selecting queue items.
  - uses: `frontend/src/data/types.ts`
  - used by: `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/InvestigatorsPage.tsx`, `frontend/src/components/ReportsPage.tsx`, `frontend/src/components/RulesPage.tsx`, `frontend/src/components/useTable.ts`, `frontend/src/lib/records.ts`
- `frontend/src/lib/records.ts`: Provides pure lookup functions to cross-reference alerts, cases, reports, and audit events.
  - uses: `frontend/src/data/ops.ts`, `frontend/src/data/types.ts`, `frontend/src/lib/queue.ts`, `frontend/src/lib/scope.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/InsightPages.tsx`
- `frontend/src/lib/scope.ts`: Defines workspace scope types and pure filtering helpers for dates, units, and jurisdictions.
  - uses: `frontend/src/data/types.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/AlertsTable.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/Header.tsx`, `frontend/src/components/ScopeContext.tsx`, `frontend/src/lib/analyticsApi.ts`, `frontend/src/lib/records.ts`
- `frontend/src/lib/session.ts`: Manages global authentication session state using an external React store.
  - uses: `frontend/src/lib/authApi.ts`, `frontend/src/lib/ledgerApi.ts`
  - used by: `frontend/src/App.tsx`, `frontend/src/components/AlertQueuePage.tsx`, `frontend/src/components/CasesPage.tsx`, `frontend/src/components/DetailPages.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/SignInPage.tsx`
- `frontend/src/lib/theme.ts`: Manages light, dark, and system theme preferences in localStorage.
  - used by: `frontend/src/components/Header.tsx`, `frontend/src/components/ProfilePage.tsx`, `frontend/src/components/useTheme.ts`, `frontend/src/main.tsx`

### repository root

- `.trivyignore.yaml`: Scopes Trivy's one accepted false positive (gcp-service-account rule in the vendored anthropic package); read by the docker-build job, guarded by tests/smoke/test_deploy_config_smoke.py.

### scripts

- `scripts/create_user.py`: Create a dashboard user (asks for the password at a hidden prompt).
  - uses: `src/vigilia/infra/db/users.py`
- `scripts/generate_bank_data.py`: Generate the synthetic bank dataset (see docs/SYNTHETIC_DATA.md).
  - uses: `src/vigilia/ml/synthetic/config.py`, `src/vigilia/ml/synthetic/generate.py`, `src/vigilia/ml/synthetic/validate.py`
- `scripts/load_bank_data_postgres.py`: Load a generated synthetic bank dataset into the Postgres ledger.
  - uses: `src/vigilia/infra/db/loader.py`
- `scripts/load_elliptic_memgraph.py`: Load the full Elliptic dataset into Memgraph (what start_memgraph.bat runs).
- `scripts/run_detector.py`: Runs alert detection against the database and selects top findings per rule.
  - uses: `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/alerts/rules.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/config.py`, `src/vigilia/infra/db/migrate.py`
- `scripts/sync_ledger_to_memgraph.py`: Runs the resumable Postgres ledger sync with a configurable hot window.
  - uses: `src/vigilia/domain/graph/ledger.py`, `src/vigilia/infra/db/config.py`, `src/vigilia/infra/graph/ledger_sync.py`
- `scripts/vigilia_desktop.pyw`: What the Vigilia shortcut runs (pythonw, no console): puts src on the path and opens the desktop app.
  - uses: `src/vigilia/desktop/window.py`

### src/vigilia

- `src/vigilia/__init__.py`: Empty package initialization file for the vigilia Python package.

### src/vigilia/api

- `src/vigilia/api/__init__.py`: Presentation layer , FastAPI routers/schemas only.
- `src/vigilia/api/main.py`: FastAPI entrypoint.
  - uses: `src/vigilia/api/middleware.py`, `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/routers/analytics.py`, `src/vigilia/api/v1/routers/audit.py`, `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/api/v1/routers/governance.py`, `src/vigilia/api/v1/routers/graph.py`, `src/vigilia/api/v1/routers/ingest.py`, `src/vigilia/api/v1/routers/investigators.py`, `src/vigilia/api/v1/routers/ledger.py`, `src/vigilia/shared/logging.py`
  - used by: `tests/integration/test_mfa_sso_postgres.py`, `tests/smoke/test_governance_smoke.py`, `tests/smoke/test_mfa_sso_smoke.py`, `tests/unit/test_governance_router.py`
- `src/vigilia/api/middleware.py`: Adds HTTP security headers such as CSP and HSTS to API responses.
  - used by: `src/vigilia/api/main.py`
- `src/vigilia/api/v1/__init__.py`: Empty package initialization file for the v1 API module.
- `src/vigilia/api/v1/routers/__init__.py`: Empty package initialization file for v1 API routers.
  - used by: `tests/integration/test_mfa_sso_postgres.py`, `tests/integration/test_sso_dex_integration.py`, `tests/smoke/test_mfa_sso_smoke.py`
- `src/vigilia/api/v1/routers/alerts.py`: Defines FastAPI router endpoints for listing and managing alerts.
  - uses: `src/vigilia/api/v1/schemas/alerts.py`, `src/vigilia/api/v1/schemas/ledger.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/infra/db/__init__.py`
  - used by: `src/vigilia/api/main.py`, `src/vigilia/api/v1/routers/investigators.py`
- `src/vigilia/api/v1/routers/analytics.py`: Dashboard analytics: the Overview, risk map, risk trend, scope options and.
  - uses: `src/vigilia/api/v1/schemas/analytics.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/analytics/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/ledger/__init__.py`, `src/vigilia/infra/db/__init__.py`
  - used by: `src/vigilia/api/main.py`
- `src/vigilia/api/v1/routers/audit.py`: The audit log, read-only, for holders of audit:read.
  - uses: `src/vigilia/api/v1/schemas/audit.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/infra/db/__init__.py`
  - used by: `src/vigilia/api/main.py`
- `src/vigilia/api/v1/routers/auth.py`: Exposes password, TOTP and OIDC sign-in, role policy and the user's own sessions.
  - uses: `src/vigilia/api/v1/schemas/auth.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/auth/factors.py`, `src/vigilia/infra/auth_crypto.py`, `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/login_attempts.py`, `src/vigilia/infra/oidc.py`, `src/vigilia/infra/passwords.py`
  - used by: `src/vigilia/api/main.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/integration/test_sso_dex_integration.py`, `tests/smoke/test_mfa_sso_smoke.py`
- `src/vigilia/api/v1/routers/governance.py`: Serves rule metadata and SARs with alert permissions and audit context.
  - uses: `src/vigilia/api/v1/security.py`, `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/governance.py`, `src/vigilia/infra/db/__init__.py`
  - used by: `src/vigilia/api/main.py`
- `src/vigilia/api/v1/routers/graph.py`: Graph explorer endpoints behind the dashboard's Investigations page.
  - uses: `src/vigilia/api/v1/schemas/graph.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/graph/ledger.py`, `src/vigilia/domain/graph/query.py`, `src/vigilia/infra/graph/__init__.py`, `src/vigilia/infra/llm/__init__.py`
  - used by: `src/vigilia/api/main.py`
- `src/vigilia/api/v1/routers/ingest.py`: Live transaction-ingestion endpoint.
  - uses: `src/vigilia/api/v1/schemas/ingest.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/graph/store.py`, `src/vigilia/infra/graph/__init__.py`
  - used by: `src/vigilia/api/main.py`
- `src/vigilia/api/v1/routers/investigators.py`: FastAPI router for listing investigator workload and auto-assigning open alerts.
  - uses: `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/schemas/alerts.py`, `src/vigilia/api/v1/schemas/investigators.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/investigators/__init__.py`, `src/vigilia/infra/db/__init__.py`
  - used by: `src/vigilia/api/main.py`
- `src/vigilia/api/v1/routers/ledger.py`: Ledger endpoints behind the dashboard's Transactions and Customers pages.
  - uses: `src/vigilia/api/v1/schemas/ledger.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/ledger/__init__.py`, `src/vigilia/infra/db/__init__.py`
  - used by: `src/vigilia/api/main.py`
- `src/vigilia/api/v1/schemas/__init__.py`: Empty package initialization file for v1 API schemas.
- `src/vigilia/api/v1/schemas/alerts.py`: Defines Pydantic response and request schemas for alert API endpoints.
  - uses: `src/vigilia/api/v1/schemas/ledger.py`, `src/vigilia/domain/alerts/__init__.py`
  - used by: `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/routers/investigators.py`, `src/vigilia/api/v1/schemas/investigators.py`
- `src/vigilia/api/v1/schemas/analytics.py`: Response schemas for the dashboard analytics endpoints.
  - uses: `src/vigilia/domain/analytics/__init__.py`
  - used by: `src/vigilia/api/v1/routers/analytics.py`
- `src/vigilia/api/v1/schemas/audit.py`: Response schemas for the audit log. Hashes are lowercase hex; event and.
  - uses: `src/vigilia/domain/audit/__init__.py`
  - used by: `src/vigilia/api/v1/routers/audit.py`
- `src/vigilia/api/v1/schemas/auth.py`: Request and response schemas for sign-in, the current user and sessions.
  - uses: `src/vigilia/domain/auth/__init__.py`
  - used by: `src/vigilia/api/v1/routers/auth.py`
- `src/vigilia/api/v1/schemas/graph.py`: Request/response schemas for the graph explorer endpoints.
  - uses: `src/vigilia/domain/graph/query.py`
  - used by: `src/vigilia/api/v1/routers/graph.py`
- `src/vigilia/api/v1/schemas/ingest.py`: Request schemas for the live transaction-ingestion endpoint.
  - uses: `src/vigilia/domain/graph/store.py`
  - used by: `src/vigilia/api/v1/routers/ingest.py`
- `src/vigilia/api/v1/schemas/investigators.py`: Pydantic request and response schemas for the investigators endpoints.
  - uses: `src/vigilia/api/v1/schemas/alerts.py`, `src/vigilia/domain/investigators/__init__.py`
  - used by: `src/vigilia/api/v1/routers/investigators.py`
- `src/vigilia/api/v1/schemas/ledger.py`: Response schemas for the ledger endpoints (Transactions / Customers pages).
  - uses: `src/vigilia/domain/ledger/__init__.py`
  - used by: `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/routers/ledger.py`, `src/vigilia/api/v1/schemas/alerts.py`
- `src/vigilia/api/v1/security.py`: Who is calling, and may they: the session cookie and permission checks.
  - uses: `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/infra/db/__init__.py`
  - used by: `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/routers/analytics.py`, `src/vigilia/api/v1/routers/audit.py`, `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/api/v1/routers/governance.py`, `src/vigilia/api/v1/routers/graph.py`, `src/vigilia/api/v1/routers/ingest.py`, `src/vigilia/api/v1/routers/investigators.py`, `src/vigilia/api/v1/routers/ledger.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/integration/test_sso_dex_integration.py`

### src/vigilia/desktop

- `src/vigilia/desktop/__init__.py`: Desktop app package: runs the whole demo stack behind one native window.
- `src/vigilia/desktop/__main__.py`: `python -m vigilia.desktop` entry point.
  - uses: `src/vigilia/desktop/window.py`
- `src/vigilia/desktop/config.py`: Launch settings (ports, compose project, skips) from the command line, plus the env handed to child processes.
  - used by: `src/vigilia/desktop/stack.py`, `src/vigilia/desktop/window.py`
- `src/vigilia/desktop/stack.py`: Starts Docker services, migrations, data, detector, API and Vite in order; stops what it started.
  - uses: `src/vigilia/desktop/config.py`
  - used by: `src/vigilia/desktop/window.py`
- `src/vigilia/desktop/window.py`: pywebview window: loading page with progress, then the dashboard; closing it stops the stack.
  - uses: `src/vigilia/desktop/config.py`, `src/vigilia/desktop/stack.py`
  - used by: `scripts/vigilia_desktop.pyw`, `src/vigilia/desktop/__main__.py`

### src/vigilia/domain

- `src/vigilia/domain/__init__.py`: Domain layer , framework-agnostic business logic.
  - used by: `src/vigilia/infra/db/alerts_repo.py`
- `src/vigilia/domain/alerts/__init__.py`: Defines core alert domain enums, SLA durations, and severity mapping helpers.
  - uses: `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/ledger/__init__.py`
  - used by: `scripts/run_detector.py`, `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/routers/governance.py`, `src/vigilia/api/v1/routers/investigators.py`, `src/vigilia/api/v1/schemas/alerts.py`, `src/vigilia/domain/governance.py`, `src/vigilia/domain/investigators/__init__.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/investigators_repo.py`, `src/vigilia/ml/training/transaction_evaluation.py`, `tests/integration/test_governance_postgres.py`, `tests/unit/test_governance_router.py`
- `src/vigilia/domain/alerts/rules.py`: Defines AML detection rule constants, thresholds, and finding builder helpers.
  - used by: `scripts/run_detector.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/ml/training/transaction_evaluation.py`, `tests/integration/test_governance_postgres.py`
- `src/vigilia/domain/analytics/__init__.py`: Ledger analytics: the Overview, risk map and risk trend read side.
  - uses: `src/vigilia/domain/ledger/__init__.py`
  - used by: `src/vigilia/api/v1/routers/analytics.py`, `src/vigilia/api/v1/schemas/analytics.py`, `src/vigilia/infra/db/analytics_repo.py`
- `src/vigilia/domain/audit/__init__.py`: The audit trail: what is recorded, and how its hash chain is built and checked.
  - used by: `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/routers/audit.py`, `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/api/v1/routers/governance.py`, `src/vigilia/api/v1/schemas/audit.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/governance.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/audit_repo.py`, `src/vigilia/infra/db/auth_repo.py`, `src/vigilia/infra/db/governance_repo.py`, `src/vigilia/infra/db/users.py`, `tests/integration/test_governance_postgres.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/smoke/test_mfa_sso_smoke.py`, `tests/unit/test_governance_router.py`
- `src/vigilia/domain/auth/__init__.py`: Authentication and authorization rules, independent of storage and HTTP.
  - uses: `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/factors.py`
  - used by: `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/routers/analytics.py`, `src/vigilia/api/v1/routers/audit.py`, `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/api/v1/routers/governance.py`, `src/vigilia/api/v1/routers/graph.py`, `src/vigilia/api/v1/routers/ingest.py`, `src/vigilia/api/v1/routers/investigators.py`, `src/vigilia/api/v1/routers/ledger.py`, `src/vigilia/api/v1/schemas/auth.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/infra/db/auth_repo.py`, `src/vigilia/infra/db/investigators_repo.py`, `src/vigilia/infra/db/users.py`, `src/vigilia/infra/login_attempts.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/unit/test_governance_router.py`
- `src/vigilia/domain/auth/factors.py`: Defines authenticator state and verifies time-based codes.
  - used by: `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/infra/db/auth_repo.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/smoke/test_mfa_sso_smoke.py`, `tests/unit/test_totp.py`
- `src/vigilia/domain/governance.py`: Defines rule and SAR records, report evidence validation and filing state.
  - uses: `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/audit/__init__.py`
  - used by: `src/vigilia/api/v1/routers/governance.py`, `src/vigilia/infra/db/governance_repo.py`, `tests/integration/test_governance_postgres.py`, `tests/unit/test_governance_domain.py`, `tests/unit/test_governance_router.py`
- `src/vigilia/domain/graph/__init__.py`: Transaction graph domain interfaces , no driver imports here (see infra/graph).
- `src/vigilia/domain/graph/ledger.py`: Defines the sync and tiered transfer graph protocols and results.
  - uses: `src/vigilia/domain/graph/query.py`
  - used by: `scripts/sync_ledger_to_memgraph.py`, `src/vigilia/api/v1/routers/graph.py`, `src/vigilia/infra/graph/ledger_sync.py`, `tests/smoke/test_ledger_graph_sync_smoke.py`
- `src/vigilia/domain/graph/query.py`: Read-only graph exploration: natural-language questions to Cypher.
  - used by: `src/vigilia/api/v1/routers/graph.py`, `src/vigilia/api/v1/schemas/graph.py`, `src/vigilia/domain/graph/ledger.py`, `src/vigilia/infra/graph/ledger_sync.py`, `src/vigilia/infra/graph/memgraph_query.py`, `src/vigilia/infra/llm/anthropic_cypher.py`, `tests/unit/test_ledger_graph_sync.py`
- `src/vigilia/domain/graph/store.py`: GraphStore interface , what the graph backend must support, not how.
  - used by: `src/vigilia/api/v1/routers/ingest.py`, `src/vigilia/api/v1/schemas/ingest.py`, `src/vigilia/infra/graph/memgraph_client.py`
- `src/vigilia/domain/investigators/__init__.py`: Domain types, repository protocol, and load-balancing auto-assign planner for investigators.
  - uses: `src/vigilia/domain/alerts/__init__.py`
  - used by: `src/vigilia/api/v1/routers/investigators.py`, `src/vigilia/api/v1/schemas/investigators.py`, `src/vigilia/infra/db/investigators_repo.py`
- `src/vigilia/domain/ledger/__init__.py`: Ledger read side: the bank's customers and its transaction event log.
  - used by: `src/vigilia/api/v1/routers/analytics.py`, `src/vigilia/api/v1/routers/ledger.py`, `src/vigilia/api/v1/schemas/ledger.py`, `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/analytics/__init__.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/ledger_repo.py`
- `src/vigilia/domain/whitelist/__init__.py`: Empty package initialization file for the whitelist domain module.

### src/vigilia/infra

- `src/vigilia/infra/__init__.py`: Infra layer , the only layer allowed to import psycopg2, boto3, etc.
  - used by: `tests/oidc_fake.py`
- `src/vigilia/infra/auth_crypto.py`: Loads authenticator encryption and OIDC configuration from deployment secrets.
  - used by: `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/infra/oidc.py`, `tests/integration/test_sso_dex_integration.py`, `tests/unit/test_oidc.py`
- `src/vigilia/infra/db/__init__.py`: Postgres access. The get_* factories are the only way application code.
  - uses: `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/analytics_repo.py`, `src/vigilia/infra/db/audit_repo.py`, `src/vigilia/infra/db/auth_repo.py`, `src/vigilia/infra/db/config.py`, `src/vigilia/infra/db/governance_repo.py`, `src/vigilia/infra/db/investigators_repo.py`, `src/vigilia/infra/db/ledger_repo.py`, `src/vigilia/infra/db/pool.py`
  - used by: `src/vigilia/api/v1/routers/alerts.py`, `src/vigilia/api/v1/routers/analytics.py`, `src/vigilia/api/v1/routers/audit.py`, `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/api/v1/routers/governance.py`, `src/vigilia/api/v1/routers/investigators.py`, `src/vigilia/api/v1/routers/ledger.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/infra/db/users.py`, `tests/integration/test_governance_postgres.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/unit/test_governance_router.py`
- `src/vigilia/infra/db/alerts_repo.py`: Implements PostgreSQL queries and repository logic for alerts and ledger scanning.
  - uses: `src/vigilia/domain/__init__.py`, `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/alerts/rules.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/ledger/__init__.py`, `src/vigilia/infra/db/audit_repo.py`, `src/vigilia/infra/db/ledger_repo.py`, `src/vigilia/infra/db/loader.py`, `src/vigilia/infra/db/pool.py`
  - used by: `scripts/run_detector.py`, `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/db/governance_repo.py`
- `src/vigilia/infra/db/analytics_repo.py`: Postgres implementation of domain.analytics.LedgerAnalytics.
  - uses: `src/vigilia/domain/analytics/__init__.py`, `src/vigilia/infra/db/ledger_repo.py`
  - used by: `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/db/investigators_repo.py`
- `src/vigilia/infra/db/audit_repo.py`: PostgresAuditLog: domain.audit.AuditLog on the audit_events table.
  - uses: `src/vigilia/domain/audit/__init__.py`, `src/vigilia/infra/db/pool.py`
  - used by: `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/auth_repo.py`, `src/vigilia/infra/db/governance_repo.py`, `tests/integration/test_governance_postgres.py`
- `src/vigilia/infra/db/auth_repo.py`: PostgresAuthStore: domain.auth.AuthStore on users, roles and sessions.
  - uses: `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/auth/factors.py`, `src/vigilia/infra/db/audit_repo.py`, `src/vigilia/infra/db/pool.py`
  - used by: `src/vigilia/infra/db/__init__.py`
- `src/vigilia/infra/db/config.py`: Where the Postgres database is.
  - used by: `scripts/run_detector.py`, `scripts/sync_ledger_to_memgraph.py`, `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/db/loader.py`, `src/vigilia/infra/db/migrate.py`, `src/vigilia/infra/graph/__init__.py`, `tests/integration/test_governance_postgres.py`, `tests/integration/test_ledger_graph_sync_integration.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/integration/test_sso_dex_integration.py`
- `src/vigilia/infra/db/governance_repo.py`: Persists rules and SARs with live alert counts and transactional audit records.
  - uses: `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/governance.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/audit_repo.py`, `src/vigilia/infra/db/pool.py`
  - used by: `src/vigilia/infra/db/__init__.py`, `tests/integration/test_governance_postgres.py`
- `src/vigilia/infra/db/investigators_repo.py`: Postgres repository aggregating active investigator workload and SLA breaches.
  - uses: `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/investigators/__init__.py`, `src/vigilia/infra/db/analytics_repo.py`, `src/vigilia/infra/db/pool.py`
  - used by: `src/vigilia/infra/db/__init__.py`
- `src/vigilia/infra/db/ledger_repo.py`: Postgres implementation of domain.ledger.LedgerReader.
  - uses: `src/vigilia/domain/ledger/__init__.py`
  - used by: `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/analytics_repo.py`
- `src/vigilia/infra/db/loader.py`: Load a generated synthetic bank dataset (Parquet) into the Postgres ledger.
  - uses: `src/vigilia/infra/db/config.py`, `src/vigilia/infra/db/migrate.py`, `src/vigilia/infra/db/rollups.py`
  - used by: `scripts/load_bank_data_postgres.py`, `src/vigilia/infra/db/alerts_repo.py`
- `src/vigilia/infra/db/migrate.py`: Apply the Alembic migrations in infra/db/migrations.
  - uses: `src/vigilia/infra/db/config.py`
  - used by: `scripts/run_detector.py`, `src/vigilia/infra/db/loader.py`, `tests/integration/test_governance_postgres.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/integration/test_sso_dex_integration.py`
- `src/vigilia/infra/db/migrations/env.py`: Alembic environment: online mode only, raw-SQL migrations (no ORM metadata).
- `src/vigilia/infra/db/migrations/versions/0001_ledger.py`: Ledger: customers, accounts and the append-only transaction event log.
- `src/vigilia/infra/db/migrations/versions/0002_ledger_rollups.py`: Ledger rollups: daily transaction totals and per-customer activity.
- `src/vigilia/infra/db/migrations/versions/0003_auth_audit.py`: Auth and audit: users, roles, permissions, server-side sessions, and an.
- `src/vigilia/infra/db/migrations/versions/0004_alerts.py`: Alembic migration creating the alerts and alert_transactions tables and trigger function.
- `src/vigilia/infra/db/migrations/versions/0005_graph_ingest_permissions.py`: Alembic migration adding graph read, ingest write permissions, and admin role.
- `src/vigilia/infra/db/migrations/versions/0006_reports_rules.py`: Creates the rule library and SAR register and seeds detector metadata.
- `src/vigilia/infra/db/migrations/versions/0007_auth_mfa_sso.py`: Adds role MFA policy, encrypted authenticators, sign-in challenges and linked OIDC identities.
- `src/vigilia/infra/db/pool.py`: Read-write Postgres connections for auth and the audit log.
  - used by: `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/db/alerts_repo.py`, `src/vigilia/infra/db/audit_repo.py`, `src/vigilia/infra/db/auth_repo.py`, `src/vigilia/infra/db/governance_repo.py`, `src/vigilia/infra/db/investigators_repo.py`, `tests/integration/test_governance_postgres.py`, `tests/integration/test_mfa_sso_postgres.py`, `tests/integration/test_sso_dex_integration.py`
- `src/vigilia/infra/db/rollups.py`: Incremental maintenance of the ledger rollups (migration 0002).
  - used by: `src/vigilia/infra/db/loader.py`
- `src/vigilia/infra/db/users.py`: Create a dashboard user. There is no default account and no sign-up page:.
  - uses: `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/passwords.py`
  - used by: `scripts/create_user.py`
- `src/vigilia/infra/graph/__init__.py`: Graph store factory.
  - uses: `src/vigilia/infra/db/config.py`, `src/vigilia/infra/graph/ledger_sync.py`, `src/vigilia/infra/graph/memgraph_client.py`, `src/vigilia/infra/graph/memgraph_query.py`
  - used by: `src/vigilia/api/v1/routers/graph.py`, `src/vigilia/api/v1/routers/ingest.py`, `tests/integration/test_ledger_graph_sync_integration.py`, `tests/unit/test_ledger_graph_sync.py`
- `src/vigilia/infra/graph/ledger_sync.py`: Streams the ledger into Memgraph and routes dated transfer reads across tiers.
  - uses: `src/vigilia/domain/graph/ledger.py`, `src/vigilia/domain/graph/query.py`
  - used by: `scripts/sync_ledger_to_memgraph.py`, `src/vigilia/infra/graph/__init__.py`, `tests/integration/test_ledger_graph_sync_integration.py`, `tests/unit/test_ledger_graph_sync.py`
- `src/vigilia/infra/graph/memgraph_client.py`: Memgraph-backed GraphStore.
  - uses: `src/vigilia/domain/graph/store.py`
  - used by: `src/vigilia/infra/graph/__init__.py`
- `src/vigilia/infra/graph/memgraph_query.py`: Memgraph-backed GraphQueryStore for the graph explorer.
  - uses: `src/vigilia/domain/graph/query.py`
  - used by: `src/vigilia/infra/graph/__init__.py`
- `src/vigilia/infra/graph/neo4j_client.py`: Neo4j-backed ArchiveStore , cold-storage target for point-in-time.
  - used by: `src/vigilia/infra/graph/snapshot_export.py`, `src/vigilia/infra/graph/write_back.py`
- `src/vigilia/infra/graph/snapshot_export.py`: Export a point-in-time snapshot of Memgraph's Transaction nodes into an.
  - uses: `src/vigilia/infra/graph/neo4j_client.py`
- `src/vigilia/infra/graph/write_back.py`: Cold-to-hot write-back: apply an archived Neo4j snapshot's rows back.
  - uses: `src/vigilia/infra/graph/neo4j_client.py`
- `src/vigilia/infra/llm/__init__.py`: LLM-backed implementations of domain interfaces.
  - uses: `src/vigilia/infra/llm/anthropic_cypher.py`
  - used by: `src/vigilia/api/v1/routers/graph.py`
- `src/vigilia/infra/llm/anthropic_cypher.py`: Claude-backed CypherGenerator.
  - uses: `src/vigilia/domain/graph/query.py`
  - used by: `src/vigilia/infra/llm/__init__.py`
- `src/vigilia/infra/login_attempts.py`: Tracks and expires failed login attempts in memory with thread safety.
  - uses: `src/vigilia/domain/auth/__init__.py`
  - used by: `src/vigilia/api/v1/routers/auth.py`, `tests/integration/test_mfa_sso_postgres.py`
- `src/vigilia/infra/oidc.py`: Builds OIDC requests and validates signed ID tokens against provider JWKS.
  - uses: `src/vigilia/infra/auth_crypto.py`
  - used by: `src/vigilia/api/v1/routers/auth.py`, `tests/oidc_fake.py`, `tests/unit/test_oidc.py`
- `src/vigilia/infra/passwords.py`: Argon2id password hashing: domain.auth.PasswordHasher.
  - used by: `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/infra/db/users.py`, `tests/integration/test_mfa_sso_postgres.py`
- `src/vigilia/infra/storage/__init__.py`: Empty package initialization file for the storage infrastructure module.

### src/vigilia/ml

- `src/vigilia/ml/__init__.py`: ML layer , graph construction, model definitions, training, inference,.
- `src/vigilia/ml/graph/__init__.py`: Empty package initialization file for the ML graph module.
  - used by: `tests/unit/test_temporal_transaction_graph.py`
- `src/vigilia/ml/graph/temporal.py`: Builds monthly causal graphs and account history features and fits training-only scaling.
  - uses: `src/vigilia/ml/synthetic/timeline.py`
  - used by: `src/vigilia/ml/training/benchmark_elliptic.py`, `src/vigilia/ml/training/benchmark_gnn.py`, `src/vigilia/ml/training/transaction_gnn.py`, `tests/integration/test_transaction_gnn_integration.py`, `tests/smoke/test_transaction_gnn_smoke.py`, `tests/unit/test_temporal_transaction_graph.py`, `tests/unit/test_transaction_gnn.py`
- `src/vigilia/ml/inference/__init__.py`: Empty package initialization file for the ML inference module.
- `src/vigilia/ml/models/__init__.py`: Empty package initialization file for the ML models module.
- `src/vigilia/ml/models/transaction_gnn.py`: Implements a directed mean-aggregation transaction encoder and binary head.
  - used by: `src/vigilia/ml/training/benchmark_elliptic.py`, `src/vigilia/ml/training/transaction_gnn.py`, `tests/integration/test_transaction_gnn_integration.py`, `tests/smoke/test_transaction_gnn_smoke.py`
- `src/vigilia/ml/registry/__init__.py`: Model registry factory.
  - uses: `src/vigilia/ml/registry/base.py`, `src/vigilia/ml/registry/local_registry.py`
  - used by: `src/vigilia/ml/training/benchmark_gnn.py`, `tests/integration/test_transaction_gnn_integration.py`
- `src/vigilia/ml/registry/base.py`: Model registry interface.
  - used by: `src/vigilia/ml/registry/__init__.py`, `src/vigilia/ml/registry/local_registry.py`
- `src/vigilia/ml/registry/local_registry.py`: Filesystem-backed model registry , the default backend until S3 is configured.
  - uses: `src/vigilia/ml/registry/base.py`
  - used by: `src/vigilia/ml/registry/__init__.py`
- `src/vigilia/ml/synthetic/__init__.py`: Synthetic bank-transaction data generator (design: docs/SYNTHETIC_DATA.md).
  - uses: `src/vigilia/ml/synthetic/config.py`
  - used by: `tests/unit/test_synthetic_parts.py`
- `src/vigilia/ml/synthetic/amounts.py`: Amount sampling and rounding habits.
  - used by: `src/vigilia/ml/synthetic/behaviour.py`, `src/vigilia/ml/synthetic/typologies.py`, `tests/unit/test_synthetic_parts.py`
- `src/vigilia/ml/synthetic/behaviour.py`: Normal (licit) behaviour, simulated per customer, one shard at a time.
  - uses: `src/vigilia/ml/synthetic/amounts.py`, `src/vigilia/ml/synthetic/timeline.py`, `src/vigilia/ml/synthetic/world.py`
  - used by: `src/vigilia/ml/synthetic/generate.py`, `tests/unit/test_synthetic_parts.py`
- `src/vigilia/ml/synthetic/config.py`: Generator configuration: size presets and dataset-level settings.
  - used by: `scripts/generate_bank_data.py`, `src/vigilia/ml/synthetic/__init__.py`, `src/vigilia/ml/synthetic/generate.py`, `src/vigilia/ml/synthetic/world.py`, `tests/integration/test_transaction_gnn_integration.py`, `tests/smoke/test_synthetic_generator_smoke.py`, `tests/unit/test_benchmark_gnn.py`, `tests/unit/test_synthetic_parts.py`
- `src/vigilia/ml/synthetic/generate.py`: End-to-end generation: world, normal shards (in parallel), patterns,.
  - uses: `src/vigilia/ml/synthetic/behaviour.py`, `src/vigilia/ml/synthetic/config.py`, `src/vigilia/ml/synthetic/labels.py`, `src/vigilia/ml/synthetic/timeline.py`, `src/vigilia/ml/synthetic/typologies.py`, `src/vigilia/ml/synthetic/world.py`
  - used by: `scripts/generate_bank_data.py`, `tests/integration/test_transaction_gnn_integration.py`, `tests/smoke/test_synthetic_generator_smoke.py`
- `src/vigilia/ml/synthetic/ids.py`: Seeding and identifiers.
- `src/vigilia/ml/synthetic/labels.py`: The investigated-label view: what a bank's AML team would actually know.
  - uses: `src/vigilia/ml/synthetic/timeline.py`, `src/vigilia/ml/synthetic/world.py`
  - used by: `src/vigilia/ml/synthetic/generate.py`
- `src/vigilia/ml/synthetic/timeline.py`: Simulation calendar, business days and time-of-day profiles.
  - used by: `src/vigilia/ml/graph/temporal.py`, `src/vigilia/ml/synthetic/behaviour.py`, `src/vigilia/ml/synthetic/generate.py`, `src/vigilia/ml/synthetic/labels.py`, `src/vigilia/ml/synthetic/typologies.py`, `src/vigilia/ml/synthetic/world.py`, `tests/unit/test_synthetic_parts.py`
- `src/vigilia/ml/synthetic/typologies.py`: Builds laundering patterns and places them throughout the simulated settlement calendar.
  - uses: `src/vigilia/ml/synthetic/amounts.py`, `src/vigilia/ml/synthetic/timeline.py`, `src/vigilia/ml/synthetic/world.py`
  - used by: `src/vigilia/ml/synthetic/generate.py`, `src/vigilia/ml/synthetic/validate.py`, `tests/unit/test_synthetic_parts.py`
- `src/vigilia/ml/synthetic/validate.py`: Checks a generated dataset before anyone trains on it.
  - uses: `src/vigilia/ml/synthetic/typologies.py`
  - used by: `scripts/generate_bank_data.py`, `tests/smoke/test_synthetic_generator_smoke.py`, `tests/unit/test_synthetic_parts.py`
- `src/vigilia/ml/synthetic/world.py`: The simulated bank: customers, their accounts, branches and external pools.
  - uses: `src/vigilia/ml/synthetic/config.py`, `src/vigilia/ml/synthetic/timeline.py`
  - used by: `src/vigilia/ml/synthetic/behaviour.py`, `src/vigilia/ml/synthetic/generate.py`, `src/vigilia/ml/synthetic/labels.py`, `src/vigilia/ml/synthetic/typologies.py`, `tests/unit/test_synthetic_parts.py`
- `src/vigilia/ml/training/__init__.py`: Empty package initialization file for the ML training module.
  - used by: `tests/integration/test_benchmark_elliptic_integration.py`, `tests/unit/test_benchmark_elliptic.py`
- `src/vigilia/ml/training/benchmark_elliptic.py`: Trains and evaluates supervised and masked-pretrained TransactionGNN models on temporal Elliptic splits.
  - uses: `src/vigilia/ml/graph/temporal.py`, `src/vigilia/ml/models/transaction_gnn.py`, `src/vigilia/ml/training/transaction_gnn.py`
  - used by: `tests/integration/test_benchmark_elliptic_integration.py`, `tests/unit/test_benchmark_elliptic.py`
- `src/vigilia/ml/training/benchmark_gnn.py`: Benchmarks synthetic data, keys checkpoints by feature schema and registers model artifacts.
  - uses: `src/vigilia/ml/graph/temporal.py`, `src/vigilia/ml/registry/__init__.py`, `src/vigilia/ml/training/transaction_evaluation.py`, `src/vigilia/ml/training/transaction_gnn.py`
  - used by: `tests/integration/test_transaction_gnn_integration.py`
- `src/vigilia/ml/training/transaction_evaluation.py`: Replays domain rules and computes PR-AUC, ROC-AUC and recall under a fixed alert budget.
  - uses: `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/alerts/rules.py`
  - used by: `src/vigilia/ml/training/benchmark_gnn.py`, `tests/smoke/test_transaction_gnn_smoke.py`, `tests/unit/test_transaction_gnn.py`
- `src/vigilia/ml/training/transaction_gnn.py`: Fits transaction GNNs with optional masked pretraining and resumable checkpoints.
  - uses: `src/vigilia/ml/graph/temporal.py`, `src/vigilia/ml/models/transaction_gnn.py`
  - used by: `src/vigilia/ml/training/benchmark_elliptic.py`, `src/vigilia/ml/training/benchmark_gnn.py`, `tests/unit/test_transaction_gnn.py`

### src/vigilia/shared

- `src/vigilia/shared/__init__.py`: Cross-cutting concerns (logging, exceptions). No dependency on any other.
- `src/vigilia/shared/logging.py`: Provides a helper function to retrieve named standard Python loggers.
  - used by: `src/vigilia/api/main.py`

### tests

- `tests/elliptic_fixture.py`: Writes a small Elliptic dataset with known and unknown labels and cross-step edges.
- `tests/oidc_fake.py`: Provides an in-process OIDC provider with signed ID tokens and JWKS.
  - uses: `src/vigilia/infra/__init__.py`, `src/vigilia/infra/oidc.py`

### tests/integration

- `tests/integration/test_benchmark_elliptic_integration.py`: Trains both models on real CSV fixtures, checks temporal metrics and verifies checkpoint reuse.
  - uses: `src/vigilia/ml/training/__init__.py`, `src/vigilia/ml/training/benchmark_elliptic.py`
- `tests/integration/test_governance_postgres.py`: Verifies rule counts, SAR persistence and audit atomicity in isolated Postgres schemas.
  - uses: `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/alerts/rules.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/governance.py`, `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/db/audit_repo.py`, `src/vigilia/infra/db/config.py`, `src/vigilia/infra/db/governance_repo.py`, `src/vigilia/infra/db/migrate.py`, `src/vigilia/infra/db/pool.py`
- `tests/integration/test_ledger_graph_sync_integration.py`: Verifies restart, backfill, eviction, and replacement against isolated Postgres and Memgraph data.
  - uses: `src/vigilia/infra/db/config.py`, `src/vigilia/infra/graph/__init__.py`, `src/vigilia/infra/graph/ledger_sync.py`
- `tests/integration/test_mfa_sso_postgres.py`: Verifies authentication migration, factor replay and OIDC linking in isolated Postgres schemas.
  - uses: `src/vigilia/api/main.py`, `src/vigilia/api/v1/routers/__init__.py`, `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/auth/factors.py`, `src/vigilia/infra/db/__init__.py`, `src/vigilia/infra/db/config.py`, `src/vigilia/infra/db/migrate.py`, `src/vigilia/infra/db/pool.py`, `src/vigilia/infra/login_attempts.py`, `src/vigilia/infra/passwords.py`
- `tests/integration/test_sso_dex_integration.py`: Verifies Dex password login and Vigilia session creation through OIDC in disposable Postgres databases.
  - uses: `src/vigilia/api/v1/routers/__init__.py`, `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/api/v1/security.py`, `src/vigilia/infra/auth_crypto.py`, `src/vigilia/infra/db/config.py`, `src/vigilia/infra/db/migrate.py`, `src/vigilia/infra/db/pool.py`
- `tests/integration/test_transaction_gnn_integration.py`: Checks fraud coverage on a generated dataset and benchmarks it through registry and checkpoint round trips.
  - uses: `src/vigilia/ml/graph/temporal.py`, `src/vigilia/ml/models/transaction_gnn.py`, `src/vigilia/ml/registry/__init__.py`, `src/vigilia/ml/synthetic/config.py`, `src/vigilia/ml/synthetic/generate.py`, `src/vigilia/ml/training/benchmark_gnn.py`

### tests/smoke

- `tests/smoke/test_benchmark_elliptic_smoke.py`: Runs the Elliptic CLI on a small dataset and checks its JSON output.
- `tests/smoke/test_governance_smoke.py`: Checks application startup and the rule and SAR OpenAPI routes.
  - uses: `src/vigilia/api/main.py`
- `tests/smoke/test_ledger_graph_sync_smoke.py`: Exercises the sync CLI with a mocked job.
  - uses: `src/vigilia/domain/graph/ledger.py`
- `tests/smoke/test_mfa_sso_smoke.py`: Exercises enrolment, sign-in and SSO through application routes and cookies.
  - uses: `src/vigilia/api/main.py`, `src/vigilia/api/v1/routers/__init__.py`, `src/vigilia/api/v1/routers/auth.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/factors.py`
- `tests/smoke/test_synthetic_generator_smoke.py`: Generates and validates a tiny Parquet dataset with illicit transactions in every simulated month.
  - uses: `src/vigilia/ml/synthetic/config.py`, `src/vigilia/ml/synthetic/generate.py`, `src/vigilia/ml/synthetic/validate.py`
- `tests/smoke/test_transaction_gnn_smoke.py`: Starts the benchmark CLI, scores a tiny split and exercises a causal graph training step.
  - uses: `src/vigilia/ml/graph/temporal.py`, `src/vigilia/ml/models/transaction_gnn.py`, `src/vigilia/ml/training/transaction_evaluation.py`

### tests/unit

- `tests/unit/test_benchmark_elliptic.py`: Checks feature scaling, causal neighborhoods, threshold selection and CLI configuration.
  - uses: `src/vigilia/ml/training/__init__.py`, `src/vigilia/ml/training/benchmark_elliptic.py`
- `tests/unit/test_benchmark_gnn.py`: Checks benchmark bounds, leakage reporting, feature cache invalidation and XGBoost inputs with mocks.
  - uses: `src/vigilia/ml/synthetic/config.py`
- `tests/unit/test_governance_domain.py`: Checks SAR source evidence, identifiers and filing state.
  - uses: `src/vigilia/domain/governance.py`
- `tests/unit/test_governance_router.py`: Checks rule and SAR HTTP contracts and audit context using fake stores.
  - uses: `src/vigilia/api/main.py`, `src/vigilia/domain/alerts/__init__.py`, `src/vigilia/domain/audit/__init__.py`, `src/vigilia/domain/auth/__init__.py`, `src/vigilia/domain/governance.py`, `src/vigilia/infra/db/__init__.py`
- `tests/unit/test_ledger_graph_sync.py`: Covers checkpoint validation, batch writes, and graph routing with mocked services.
  - uses: `src/vigilia/domain/graph/query.py`, `src/vigilia/infra/graph/__init__.py`, `src/vigilia/infra/graph/ledger_sync.py`
- `tests/unit/test_oidc.py`: Checks OIDC configuration, PKCE and signed ID token validation.
  - uses: `src/vigilia/infra/auth_crypto.py`, `src/vigilia/infra/oidc.py`
- `tests/unit/test_synthetic_parts.py`: Checks synthetic generator components, including monthly fraud placement and schedule constraints.
  - uses: `src/vigilia/ml/synthetic/__init__.py`, `src/vigilia/ml/synthetic/amounts.py`, `src/vigilia/ml/synthetic/behaviour.py`, `src/vigilia/ml/synthetic/config.py`, `src/vigilia/ml/synthetic/timeline.py`, `src/vigilia/ml/synthetic/typologies.py`, `src/vigilia/ml/synthetic/validate.py`, `src/vigilia/ml/synthetic/world.py`
- `tests/unit/test_temporal_transaction_graph.py`: Checks causal edges, account histories, monthly context, scaling, splits and input hashes.
  - uses: `src/vigilia/ml/graph/__init__.py`, `src/vigilia/ml/graph/temporal.py`
- `tests/unit/test_totp.py`: Checks TOTP against RFC vectors, the accepted clock window and setup URI generation.
  - uses: `src/vigilia/domain/auth/factors.py`
- `tests/unit/test_transaction_gnn.py`: Tests masked inputs, supervision masks, alert rankings and trigger attribution.
  - uses: `src/vigilia/ml/graph/temporal.py`, `src/vigilia/ml/training/transaction_evaluation.py`, `src/vigilia/ml/training/transaction_gnn.py`
