import { Track } from "../../../../components/orders";

export default async function Page({ params }: PageProps<"/orders/[id]">) {
  return <Track id={(await params).id} />;
}
