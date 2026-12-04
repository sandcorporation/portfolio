// Browser error reports to our self-hosted GlitchTip (issue 235). The page shell puts the DSN and
// the deployed release in window.__PUBLIC__ only when SENTRY_DSN_FRONTEND is set and never on
// /print/ pages; without it nothing loads. The SDK is a separate chunk (dynamic import) so the first
// screen does not get heavier.

export interface PublicConfig {
  sentryDsn?: string;
  sentryRelease?: string;
  sentryEnvironment?: string;
}

declare global {
  interface Window {
    __PUBLIC__?: PublicConfig;
  }
}

export interface ReporterOptions {
  dsn: string;
  release: string | undefined;
  environment: string;
}

type Loader = () => Promise<{ start: (options: ReporterOptions) => void }>;

/** Start the reporter when the shell handed us a DSN. Resolves true if it started. */
export async function startErrorReporting(
  config: PublicConfig | undefined = window.__PUBLIC__,
  load: Loader = () => import("./sentry"),
): Promise<boolean> {
  const dsn = config?.sentryDsn?.trim();
  if (!dsn) return false;
  // The chunk is tried twice (a stale tab after a deploy or a flaky network rejects the import);
  // error reporting is optional, so after the retry the page goes on without it.
  let reporter: Awaited<ReturnType<Loader>> | undefined;
  for (let attempt = 0; attempt < 2 && !reporter; attempt++) {
    try {
      reporter = await load();
    } catch {
      // try once more, then give up quietly
    }
  }
  if (!reporter) return false;
  reporter.start({
    dsn,
    release: config?.sentryRelease || undefined,
    environment: config?.sentryEnvironment || "production",
  });
  return true;
}
