"use client";
import { useEffect } from "react";
import { AlarmDetail } from "@/components/alarm";
import { Loading, Trouble, useId_ } from "@/components/bits";
import { useData } from "@/lib/api";

export default function Page() {
  const id = useId_(), { data, error } = useData(id ? `/alarm/${id}` : null, 30_000);
  useEffect(() => { if (data) document.title = `Alarm on ${data.a.machine} | Sensor Check`; }, [data]);
  if (!data) return error || !id ? <Trouble error={error ?? { title: "Choose an alarm", text: "The address of this page has no alarm in it.", status: 404 }} /> : <Loading />;
  return <AlarmDetail d={data} />;
}
