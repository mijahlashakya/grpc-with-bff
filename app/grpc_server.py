"""gRPC server serving the identical dataset over protobuf/HTTP-2."""
import os
import sys
from concurrent import futures

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "gen"))

import grpc
import catalog_pb2 as pb
import catalog_pb2_grpc as pb_grpc
from app.data import PRODUCTS, BY_ID

HOST = "127.0.0.1"
PORT = int(os.environ.get("GRPC_PORT", "50051"))


def to_message(p):
    return pb.Product(
        id=p["id"],
        sku=p["sku"],
        name=p["name"],
        price=p["price"],
        stock=p["stock"],
        active=p["active"],
        category=p["category"],
        tags=p["tags"],
        dims=pb.Dimensions(**p["dims"]),
        updated_at=p["updated_at"],
    )


class CatalogService(pb_grpc.CatalogServicer):
    def GetProduct(self, request, context):
        p = BY_ID.get(request.id)
        if p is None:
            context.abort(grpc.StatusCode.NOT_FOUND, f"product {request.id} not found")
        print(f"[grpc] GetProduct(id={request.id})")
        return to_message(p)

    def ListProducts(self, request, context):
        items = PRODUCTS
        if request.category:
            items = [p for p in items if p["category"] == request.category]
        if request.limit:
            items = items[: request.limit]
        print(f"[grpc] ListProducts(limit={request.limit}, category={request.category})"
              f" -> {len(items)}")
        return pb.ListResponse(products=[to_message(p) for p in items], total=len(items))

    def StreamProducts(self, request, context):
        items = PRODUCTS[: request.limit] if request.limit else PRODUCTS
        print(f"[grpc] StreamProducts -> {len(items)} messages")
        for p in items:
            yield to_message(p)


if __name__ == "__main__":
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    pb_grpc.add_CatalogServicer_to_server(CatalogService(), server)
    server.add_insecure_port(f"{HOST}:{PORT}")
    server.start()
    print(f"[grpc] protobuf/HTTP-2 server on {HOST}:{PORT}")
    server.wait_for_termination()
