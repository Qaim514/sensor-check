"use client";
import { Loading, Trouble, useId_ } from "@/components/bits";
import { Setup } from "@/components/setup";
import { useData } from "@/lib/api";

export default function Page() {
  const id = useId_(), { data, error } = useData(id ? `/run/${id}/setup` : null);
  if (!data) return error || !id ? <Trouble error={error ?? { title: "Choose a report", text: "The address of this page has no report in it.", status: 404 }} /> : <Loading />;
  return <Setup d={data} back={`/report?id=${id}`} />;
}
