declare namespace Cloudflare {
  interface Env {
    PATH_ADMIN_EMAIL?: string;
    DB?: D1Database;
    BUCKET?: R2Bucket;
  }
}
