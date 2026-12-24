import { citizenFrom } from "@/lib/server/citizen";
import { Home } from "./Home";

export default async function Route({ params }: { params: Promise<{ citizen: string }> }) {
  return <Home citizen={await citizenFrom(params)} />;
}
