import { Trouble } from "@/components/bits";

export default function NotFound() {
  return <Trouble error={{ title: "This page is not here", text: "The address may be old, or something was deleted. Everything else starts from the overview.", status: 404 }} />;
}
