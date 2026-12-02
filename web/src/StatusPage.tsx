import { useEffect, useState } from "react";

const SERVICES = ["users-ratings", "catalog", "recommender", "ai"] as const;

type Status = "checking" | "up" | "down";

async function checkHealth(service: string): Promise<Status> {
  try {
    const response = await fetch(`/api/${service}/health`, { signal: AbortSignal.timeout(5000) });
    return response.ok ? "up" : "down";
  } catch {
    return "down";
  }
}

export function StatusPage() {
  return (
    <>
      <h1>Status</h1>
      <ul>
        {SERVICES.map((service) => (
          <ServiceStatus key={service} service={service} />
        ))}
      </ul>
    </>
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
