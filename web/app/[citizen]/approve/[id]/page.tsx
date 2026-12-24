import { citizenFrom } from "@/lib/server/citizen";
import { ApproveView } from "./ApproveView";

type Props = {
  params: Promise<{ citizen: string; id: string }>;
  searchParams: Promise<{ was?: string | string[] }>;
};

export default async function Route({ params, searchParams }: Props) {
  const { was } = await searchParams;
  return <ApproveView citizen={await citizenFrom(params)} id={(await params).id} was={typeof was === "string" ? was : undefined} />;
}
