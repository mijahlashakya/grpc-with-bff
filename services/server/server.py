"""Server container: the real gRPC backend.

Serves the catalog over protobuf/HTTP-2. Adds SearchProducts and CreateProduct
so requests carry user-controlled strings -- the payloads a WAAP must inspect.
Plaintext today; TLS termination is a future add-on (see STACK.md).
"""
import os
import sys
from concurrent import futures

ROOT = os.environ.get("APP_ROOT", "/app")
for p in (ROOT, os.path.join(ROOT, "gen")):
    if p not in sys.path:
        sys.path.insert(0, p)

import grpc
import catalog_pb2 as pb
import catalog_pb2_grpc as pb_grpc
from app.data import PRODUCTS, BY_ID

HOST = os.environ.get("SERVER_HOST", "0.0.0.0")
PORT = int(os.environ.get("SERVER_PORT", "50052"))

# Mutable copy so CreateProduct can append.
STATE = [dict(p) for p in PRODUCTS]
INDEX = {p["id"]: p for p in STATE}
_next_id = [max(INDEX) + 1]


def to_message(p):
    return pb.Product(
        id=p["id"], sku=p["sku"], name=p["name"], price=p["price"],
        stock=p["stock"], active=p["active"], category=p["category"],
        tags=p["tags"], dims=pb.Dimensions(**p["dims"]), updated_at=p["updated_at"],
    )


class CatalogService(pb_grpc.CatalogServicer):
    def GetProduct(self, request, context):
        p = INDEX.get(request.id)
        if p is None:
            context.abort(grpc.StatusCode.NOT_FOUND, f"product {request.id} not found")
        print(f"[server] GetProduct(id={request.id})", flush=True)
        return to_message(p)

    def ListProducts(self, request, context):
        items = STATE
        if request.category:
            items = [p for p in items if p["category"] == request.category]
        if request.limit:
            items = items[: request.limit]
        print(f"[server] ListProducts -> {len(items)}", flush=True)
        return pb.ListResponse(products=[to_message(p) for p in items], total=len(items))

    def StreamProducts(self, request, context):
        items = STATE[: request.limit] if request.limit else STATE
        print(f"[server] StreamProducts -> {len(items)}", flush=True)
        for p in items:
            yield to_message(p)

    def SearchProducts(self, request, context):
        q = request.query.lower()
        # Deliberately naive substring search over name/sku/tags. The point is
        # that request.query is attacker-controlled and flows into the backend.
        hits = []
        for p in STATE:
            hay = " ".join([p["name"], p["sku"], " ".join(p["tags"])]).lower()
            if q in hay:
                if request.category and p["category"] != request.category:
                    continue
                hits.append(p)
        if request.max_results:
            hits = hits[: request.max_results]
        print(f"[server] SearchProducts(query={request.query!r}) -> {len(hits)}", flush=True)
        return pb.ListResponse(products=[to_message(p) for p in hits], total=len(hits))

    def CreateProduct(self, request, context):
        pid = _next_id[0]
        _next_id[0] += 1
        rec = {
            "id": pid, "sku": request.sku, "name": request.name,
            "price": request.price, "stock": request.stock, "active": True,
            "category": request.category or 0, "tags": list(request.tags),
            "dims": {"width_cm": 0.0, "height_cm": 0.0, "depth_cm": 0.0, "weight_kg": 0.0},
            "updated_at": 0,
        }
        STATE.append(rec)
        INDEX[pid] = rec
        print(f"[server] CreateProduct(sku={request.sku!r}, name={request.name!r}) "
              f"-> id={pid}", flush=True)
        return to_message(rec)


def main():
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=16),
        options=[
            ("grpc.max_receive_message_length", 4 * 1024 * 1024),
            ("grpc.max_send_message_length", 4 * 1024 * 1024),
        ],
    )
    pb_grpc.add_CatalogServicer_to_server(CatalogService(), server)
    server.add_insecure_port(f"{HOST}:{PORT}")
    server.start()
    print(f"[server] gRPC (plaintext HTTP/2) on {HOST}:{PORT}", flush=True)
    server.wait_for_termination()


if __name__ == "__main__":
    main()
