/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** The commit a release was built from (web/Dockerfile, set by infra/aws/release.sh). */
  readonly VITE_VERSION?: string;
}
