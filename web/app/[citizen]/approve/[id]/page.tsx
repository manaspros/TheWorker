import { citizenFrom } from "@/lib/server/citizen";
import { ApproveView } from "./ApproveView";

export default async function Route({ params }: { params: Promise<{ citizen: string; id: string }> }) {
  return <ApproveView citizen={await citizenFrom(params)} id={(await params).id} />;
}
