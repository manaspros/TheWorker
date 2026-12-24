import { proxy } from "@/lib/server/proxy";

async function handle(request: Request, context: { params: Promise<{ path: string[] }> }) {
  return proxy(request, { part: "office" }, (await context.params).path);
}

export { handle as GET, handle as POST };
