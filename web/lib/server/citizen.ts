import { notFound } from "next/navigation";
import { isCitizen, type Citizen } from "../types.ts";

export async function citizenFrom(params: Promise<{ citizen: string }>): Promise<Citizen> {
  const { citizen } = await params;
  if (!isCitizen(citizen)) notFound();
  return citizen;
}
