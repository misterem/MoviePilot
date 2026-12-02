import { useEffect } from "react";

/** The browser tab's title while the calling page is shown. */
export function usePageTitle(title: string | undefined) {
  useEffect(() => {
    if (title) document.title = `${title} | MoviePilot`;
    return () => {
      document.title = "MoviePilot";
    };
  }, [title]);
}
