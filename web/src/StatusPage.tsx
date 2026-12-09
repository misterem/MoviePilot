import { useEffect, useState } from "react";
import { usePageTitle } from "./usePageTitle";

const SERVICES = ["users-ratings", "catalog", "recommender", "ai"] as const;

type Status = "checking" | "up" | "down";

const COMMITS = "https://github.com/misterem/MoviePilot/commit/";

async function checkHealth(service: string): Promise<Status> {
  try {
    const response = await fetch(`/api/${service}/health`, { signal: AbortSignal.timeout(5000) });
    return response.ok ? "up" : "down";
  } catch {
    return "down";
  }
}

export function StatusPage() {
  usePageTitle("Status");
  return (
    <>
      <h1>Status</h1>
      <ul>
        {SERVICES.map((service) => (
          <ServiceStatus key={service} service={service} />
        ))}
      </ul>
      <Version />
    </>
  );
}

/** The commit this release was built from: release.sh passes it into the UI build, and every image
 * of a release comes from the same commit. A local build has none. */
function Version() {
  const commit = import.meta.env.VITE_VERSION;
  if (!commit) return <p>Version: local build</p>;
  return (
    <p>
      Version:{" "}
      <a href={COMMITS + commit} title={commit}>
        {commit.slice(0, 7)}
      </a>
    </p>
  );
}

function ServiceStatus({ service }: { service: string }) {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    let active = true;
    checkHealth(service).then((result) => {
      if (active) setStatus(result);
    });
    return () => {
      active = false;
    };
  }, [service]);

  return <li>{`${service}: ${status}`}</li>;
}
