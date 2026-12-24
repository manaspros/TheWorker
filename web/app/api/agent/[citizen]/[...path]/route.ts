import { apiError } from "@/lib/server/backend";
import { proxy } from "@/lib/server/proxy";
import { isCitizen } from "@/lib/types";

async function handle(request: Request, context: { params: Promise<{ citizen: string; path: string[] }> }) {
  const { citizen, path } = await context.params;
  return isCitizen(citizen) ? proxy(request, { part: "agent", citizen }, path) : apiError(404, "NOT_FOUND");
}

export { handle as GET, handle as POST };
