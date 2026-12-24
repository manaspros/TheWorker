import { citizenFrom } from "@/lib/server/citizen";
import { SkillsView } from "./SkillsView";

export default async function Route({ params }: { params: Promise<{ citizen: string }> }) {
  return <SkillsView citizen={await citizenFrom(params)} />;
}
