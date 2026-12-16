/** Cloudflare Worker entry point for the remote backend. */

import { Env, WorkerConfig } from "./config";
import { RemoteApp } from "./remote_app";

export default {
  fetch(request: Request, env: Env): Promise<Response> {
    return new RemoteApp(new WorkerConfig(env)).handle(request);
  },
};
