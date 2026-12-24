import { citizenFrom } from "@/lib/server/citizen";
import { ProfileView } from "./ProfileView";

export default async function Route({ params }: { params: Promise<{ citizen: string }> }) {
  return <ProfileView citizen={await citizenFrom(params)} />;
}
