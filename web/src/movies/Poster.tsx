import { useState } from "react";

interface Props {
  title: string;
  path: string | null;
  size: "w342" | "w500";
}

/** The poster, or the title on a plain card if there is none or it does not load. */
export function Poster({ title, path, size }: Props) {
  const [failed, setFailed] = useState(false);
  if (!path || failed) {
    return (
      <div className="poster poster-missing" aria-hidden="true">
        {title}
      </div>
    );
  }
  return (
    <img
      className="poster"
      src={`https://image.tmdb.org/t/p/${size}${path}`}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}
