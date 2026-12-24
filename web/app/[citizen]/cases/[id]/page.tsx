import { citizenFrom } from "@/lib/server/citizen";
import { CaseView } from "./CaseView";

export default async function Route({ params }: { params: Promise<{ citizen: string; id: string }> }) {
  return <CaseView citizen={await citizenFrom(params)} id={(await params).id} />;
}
