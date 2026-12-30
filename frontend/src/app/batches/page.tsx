import { redirect } from "next/navigation";

// Preserve existing bookmarks to the former duplicate overview.
export default function BatchesPage() {
  redirect("/#batches");
}
