"""
Neo4j projection, switched off.

Audits read everything from PostgreSQL. This backend copied carriers, contracts,
lanes, shipments, BOLs and bills to Neo4j and is kept, commented out, for a
feature that needs to follow many links (see docs/architecture-decisions.md).

To bring it back, also uncomment the neo4j lines in requirements.txt,
requirements.lock, app/config.py, .env.example and docker-compose.yml, then
decide who calls ``build`` (a full copy of one workspace) and
``add_freight_bill`` (one bill). ``detect_anomalies_for_bill`` returned the
checks that ``rules.check_against_records`` makes now.
"""

# import json
#
# from sqlalchemy import select
# from sqlalchemy.ext.asyncio import AsyncSession
# from sqlalchemy.orm import selectinload
#
# from app.agent.rules import normalize_bill_number
# from app.config import get_settings
# from app.models.db_models import BillOfLading, Carrier, CarrierContract, FreightBill, Shipment
# from app.tenancy import normalize_tenant_id
#
# settings = get_settings()
#
#
# _BILL_PROPERTIES = (
#     "id", "tenant_id", "carrier_id", "carrier_name", "bill_number", "shipment_reference", "lane", "billed_weight_kg",
#     "rate_per_kg", "base_charge", "fuel_surcharge", "gst_amount", "total_amount",
# )
#
#
# def bill_properties(bill: dict) -> dict:
#     """The plain values the projection keeps of a bill; graph properties cannot hold lines or extras."""
#     lines = bill.get("lines") or [bill]
#     return {
#         **{name: bill.get(name) for name in _BILL_PROPERTIES},
#         "line_count": len(lines),
#         "shipment_references": sorted({line["shipment_reference"] for line in lines if line.get("shipment_reference")}),
#     }
#
#
# async def _bills(db: AsyncSession, tenant_id: str) -> list[dict]:
#     """Properties of every bill in a workspace."""
#     rows = (await db.execute(
#         select(FreightBill).where(FreightBill.tenant_id == tenant_id).options(selectinload(FreightBill.lines))
#     )).scalars().all()
#     return [bill_properties({
#         **{name: getattr(fb, name) for name in _BILL_PROPERTIES},
#         "lines": [{"shipment_reference": line.shipment_reference} for line in fb.lines],
#     }) for fb in rows]
#
#
# def _highest_rate_rows(rate_card: list[dict]) -> dict[str, dict]:
#     """One row per lane for the projection. With weight slabs it is the highest
#     rate, so a light load at its own slab's rate is not an outlier."""
#     rows: dict[str, dict] = {}
#     for row in rate_card:
#         lane = row.get("lane")
#         if lane and (lane not in rows or (row.get("rate_per_kg") or 0) > (rows[lane].get("rate_per_kg") or 0)):
#             rows[lane] = row
#     return rows
#
#
# class Neo4jGraphBackend:
#     process_local = False
#
#     """Neo4j-backed graph traversal store for production workloads."""
#
#     def __init__(self) -> None:
#         from neo4j import AsyncGraphDatabase
#
#         self._driver = AsyncGraphDatabase.driver(
#             settings.neo4j_uri,
#             auth=(settings.neo4j_user, settings.neo4j_password),
#             max_connection_pool_size=settings.neo4j_max_connection_pool_size,
#         )
#         self._database = settings.neo4j_database
#         self._schema_ready = False
#
#     async def close(self) -> None:
#         await self._driver.close()
#
#     async def health(self) -> dict:
#         await self._driver.verify_connectivity()
#         return {"backend": "neo4j", "status": "ok", "database": self._database}
#
#     async def _execute(self, query: str, **params):
#         async with self._driver.session(database=self._database) as session:
#             result = await session.run(query, **params)
#             return await result.data()
#
#     @staticmethod
#     def _contract_props(row: dict) -> dict:
#         rate_card = row.pop("rate_card", [])
#         return {**row, "rate_card_json": json.dumps(rate_card)}
#
#     async def _ensure_schema(self) -> None:
#         if self._schema_ready:
#             return
#         statements = [
#             "CREATE CONSTRAINT tenant_carrier_id IF NOT EXISTS FOR (n:Carrier) REQUIRE (n.tenant_id, n.id) IS UNIQUE",
#             "CREATE CONSTRAINT tenant_contract_id IF NOT EXISTS FOR (n:Contract) REQUIRE (n.tenant_id, n.id) IS UNIQUE",
#             "CREATE CONSTRAINT tenant_lane_id IF NOT EXISTS FOR (n:Lane) REQUIRE (n.tenant_id, n.id) IS UNIQUE",
#             "CREATE CONSTRAINT tenant_shipment_id IF NOT EXISTS FOR (n:Shipment) REQUIRE (n.tenant_id, n.id) IS UNIQUE",
#             "CREATE CONSTRAINT tenant_bol_id IF NOT EXISTS FOR (n:BOL) REQUIRE (n.tenant_id, n.id) IS UNIQUE",
#             "CREATE CONSTRAINT tenant_freight_bill_id IF NOT EXISTS FOR (n:FreightBill) REQUIRE (n.tenant_id, n.id) IS UNIQUE",
#             "CREATE INDEX freight_bill_duplicate_lookup_v2 IF NOT EXISTS FOR (n:FreightBill) ON (n.tenant_id, n.bill_number_normalized, n.carrier_id)",
#             "CREATE INDEX shipment_tenant_lookup IF NOT EXISTS FOR (n:Shipment) ON (n.tenant_id, n.id)",
#             "CREATE INDEX lane_tenant_lookup IF NOT EXISTS FOR (n:Lane) ON (n.tenant_id, n.lane)",
#         ]
#         async with self._driver.session(database=self._database) as session:
#             for statement in statements:
#                 await session.run(statement)
#         self._schema_ready = True
#
#     async def build(self, db: AsyncSession, tenant_id: str) -> None:
#         tenant_id = normalize_tenant_id(tenant_id)
#         await self._ensure_schema()
#
#         carriers = (
#             await db.execute(select(Carrier).where(Carrier.tenant_id == tenant_id))
#         ).scalars().all()
#         contracts = (
#             await db.execute(select(CarrierContract).where(CarrierContract.tenant_id == tenant_id))
#         ).scalars().all()
#         shipments = (
#             await db.execute(select(Shipment).where(Shipment.tenant_id == tenant_id))
#         ).scalars().all()
#         bols = (
#             await db.execute(select(BillOfLading).where(BillOfLading.tenant_id == tenant_id))
#         ).scalars().all()
#         freight_bills = await _bills(db, tenant_id)
#
#         async with self._driver.session(database=self._database) as session:
#             await session.run("MATCH (n {tenant_id: $tenant_id}) DETACH DELETE n", tenant_id=tenant_id)
#
#             await session.run(
#                 """
#                 UNWIND $rows AS row
#                 MERGE (c:Carrier {tenant_id: row.tenant_id, id: row.id})
#                 SET c += row
#                 """,
#                 rows=[{
#                     "tenant_id": tenant_id,
#                     "id": c.id,
#                     "type": "carrier",
#                     "name": c.name,
#                     "code": c.carrier_code,
#                     "status": c.status,
#                 } for c in carriers],
#             )
#
#             contract_rows = []
#             lane_rows = []
#             for cc in contracts:
#                 contract_rows.append({
#                     "tenant_id": tenant_id,
#                     "id": cc.id,
#                     "type": "contract",
#                     "carrier_id": cc.carrier_id,
#                     "effective_date": cc.effective_date,
#                     "expiry_date": cc.expiry_date,
#                     "status": cc.status,
#                     "rate_card": cc.rate_card,
#                     "notes": cc.notes,
#                 })
#                 for lane, rate_row in _highest_rate_rows(cc.rate_card).items():
#                     lane_rows.append({
#                         "tenant_id": tenant_id,
#                         "contract_id": cc.id,
#                         "lane_id": lane,
#                         "lane": lane,
#                         "rate_row_json": json.dumps(rate_row),
#                         "rate_per_kg": rate_row.get("rate_per_kg"),
#                         "fuel_surcharge_percent": rate_row.get("fuel_surcharge_percent"),
#                         "min_weight_kg": rate_row.get("min_weight_kg"),
#                     })
#
#             await session.run(
#                 """
#                 UNWIND $rows AS row
#                 MERGE (cc:Contract {tenant_id: row.tenant_id, id: row.id})
#                 SET cc += row
#                 WITH cc, row
#                 MATCH (c:Carrier {tenant_id: row.tenant_id, id: row.carrier_id})
#                 MERGE (c)-[:HAS_CONTRACT]->(cc)
#                 """,
#                 rows=[self._contract_props(dict(row)) for row in contract_rows],
#             )
#             await session.run(
#                 """
#                 UNWIND $rows AS row
#                 MERGE (l:Lane {tenant_id: row.tenant_id, id: row.lane_id})
#                 SET l.tenant_id = row.tenant_id, l.lane = row.lane, l.type = 'lane'
#                 WITH l, row
#                 MATCH (cc:Contract {tenant_id: row.tenant_id, id: row.contract_id})
#                 MERGE (cc)-[r:COVERS_LANE]->(l)
#                 SET r.rate_row_json = row.rate_row_json,
#                     r.rate_per_kg = row.rate_per_kg,
#                     r.fuel_surcharge_percent = row.fuel_surcharge_percent,
#                     r.min_weight_kg = row.min_weight_kg
#                 """,
#                 rows=lane_rows,
#             )
#
#             await session.run(
#                 """
#                 UNWIND $rows AS row
#                 MERGE (s:Shipment {tenant_id: row.tenant_id, id: row.id})
#                 SET s += row
#                 WITH s, row
#                 MATCH (c:Carrier {tenant_id: row.tenant_id, id: row.carrier_id})
#                 MERGE (c)-[:HAS_SHIPMENT]->(s)
#                 WITH s, row
#                 OPTIONAL MATCH (cc:Contract {tenant_id: row.tenant_id, id: row.contract_id})
#                 FOREACH (_ IN CASE WHEN cc IS NULL THEN [] ELSE [1] END |
#                     MERGE (cc)-[:HAS_SHIPMENT]->(s)
#                 )
#                 """,
#                 rows=[{
#                     "tenant_id": tenant_id,
#                     "id": s.id,
#                     "type": "shipment",
#                     "carrier_id": s.carrier_id,
#                     "contract_id": s.contract_id,
#                     "lane": s.lane,
#                     "shipment_date": s.shipment_date,
#                     "status": s.status,
#                     "total_weight_kg": s.total_weight_kg,
#                 } for s in shipments],
#             )
#
#             await session.run(
#                 """
#                 UNWIND $rows AS row
#                 MERGE (b:BOL {tenant_id: row.tenant_id, id: row.id})
#                 SET b += row
#                 WITH b, row
#                 MATCH (s:Shipment {tenant_id: row.tenant_id, id: row.shipment_id})
#                 MERGE (s)-[:HAS_BOL]->(b)
#                 """,
#                 rows=[{
#                     "tenant_id": tenant_id,
#                     "id": b.id,
#                     "type": "bol",
#                     "shipment_id": b.shipment_id,
#                     "delivery_date": b.delivery_date,
#                     "actual_weight_kg": b.actual_weight_kg,
#                 } for b in bols],
#             )
#
#             for bill in freight_bills:
#                 await self.add_freight_bill(tenant_id, bill["id"], bill)
#
#     async def add_freight_bill(self, tenant_id: str, fb_id: str, fb_data: dict) -> None:
#         tenant_id = normalize_tenant_id(tenant_id)
#         await self._ensure_schema()
#         await self._execute(
#             """
#             MERGE (fb:FreightBill {tenant_id: $tenant_id, id: $fb_id})
#             SET fb += $props, fb.type = 'freight_bill'
#             WITH fb
#             CALL (fb) {
#               MATCH (fb)-[old:REFERENCES]->(gone:Shipment)
#               WHERE NOT gone.id IN $shipment_references
#               DELETE old
#             }
#             CALL (fb) {
#               MATCH (s:Shipment {tenant_id: $tenant_id})
#               WHERE s.id IN $shipment_references
#               MERGE (fb)-[:REFERENCES]->(s)
#             }
#             """,
#             tenant_id=tenant_id,
#             fb_id=fb_id,
#             shipment_references=fb_data.get("shipment_references")
#             or [ref for ref in [fb_data.get("shipment_reference")] if ref],
#             props={
#                 **fb_data,
#                 "tenant_id": tenant_id,
#                 "id": fb_id,
#                 "bill_number_normalized": normalize_bill_number(fb_data.get("bill_number")),
#             },
#         )
#
#     async def get_contracts_for_lane(self, tenant_id: str, carrier_id: str, lane: str) -> list[dict]:
#         rows = await self._execute(
#             """
#             MATCH (:Carrier {tenant_id: $tenant_id, id: $carrier_id})-[:HAS_CONTRACT]->(cc:Contract)-[r:COVERS_LANE]->(:Lane {tenant_id: $tenant_id, lane: $lane})
#             RETURN properties(cc) AS contract, r.rate_row_json AS rate_row_json
#             """,
#             tenant_id=normalize_tenant_id(tenant_id),
#             carrier_id=carrier_id,
#             lane=lane,
#         )
#         results = []
#         for row in rows:
#             contract = dict(row["contract"])
#             contract["rate_card"] = json.loads(contract.pop("rate_card_json", "[]"))
#             contract["matched_rate_row"] = json.loads(row["rate_row_json"] or "{}")
#             results.append(contract)
#         return results
#
#     async def get_bols_for_shipment(self, tenant_id: str, shipment_id: str) -> list[dict]:
#         rows = await self._execute(
#             """
#             MATCH (:Shipment {tenant_id: $tenant_id, id: $shipment_id})-[:HAS_BOL]->(b:BOL)
#             RETURN properties(b) AS node
#             """,
#             tenant_id=normalize_tenant_id(tenant_id),
#             shipment_id=shipment_id,
#         )
#         return [row["node"] for row in rows]
#
#     async def detect_anomalies_for_bill(self, tenant_id: str, bill_id: str, include_duplicates: bool = True) -> list[dict]:
#         tenant_id = normalize_tenant_id(tenant_id)
#         rows = await self._execute(
#             """
#             MATCH (fb:FreightBill {tenant_id: $tenant_id, id: $bill_id})
#             CALL (fb) {
#               MATCH (other:FreightBill {tenant_id: fb.tenant_id, bill_number_normalized: fb.bill_number_normalized})
#               WHERE other.id <> fb.id
#                 AND (
#                   (fb.carrier_id IS NOT NULL AND other.carrier_id = fb.carrier_id)
#                   OR (fb.carrier_id IS NULL AND toLower(trim(other.carrier_name)) = toLower(trim(fb.carrier_name)))
#                 )
#               RETURN collect(other.id) AS duplicate_ids
#             }
#             CALL (fb) {
#               OPTIONAL MATCH (fb)-[:REFERENCES]->(:Shipment)-[:HAS_BOL]->(bol:BOL)
#               RETURN sum(coalesce(bol.actual_weight_kg, 0)) AS bol_weight
#             }
#             CALL (fb) {
#               OPTIONAL MATCH (:Carrier {tenant_id: fb.tenant_id, id: fb.carrier_id})-[:HAS_CONTRACT]->(:Contract)-[r:COVERS_LANE]->(:Lane {tenant_id: fb.tenant_id, lane: fb.lane})
#               RETURN max(r.rate_per_kg) AS contracted_rate
#             }
#             RETURN properties(fb) AS bill,
#                    duplicate_ids,
#                    bol_weight,
#                    contracted_rate
#             """,
#             tenant_id=tenant_id,
#             bill_id=bill_id,
#         )
#         if not rows:
#             return []
#
#         row = rows[0]
#         return _graph_findings(
#             row["bill"], (row.get("duplicate_ids") or []) if include_duplicates else [], float(row.get("bol_weight") or 0),
#             row.get("contracted_rate"), source="Cypher",
#         )
#
#     async def find_duplicate_bill_ids(
#         self,
#         tenant_id: str,
#         bill_number: str,
#         carrier_id: str | None,
#         carrier_name: str | None,
#         exclude_bill_id: str,
#     ) -> list[str]:
#         tenant_id = normalize_tenant_id(tenant_id)
#         if carrier_id:
#             rows = await self._execute(
#                 """
#                 MATCH (fb:FreightBill {tenant_id: $tenant_id, bill_number_normalized: $bill_number_normalized, carrier_id: $carrier_id})
#                 WHERE fb.id <> $exclude_bill_id
#                 RETURN fb.id AS id
#                 """,
#                 tenant_id=tenant_id,
#                 bill_number_normalized=normalize_bill_number(bill_number),
#                 carrier_id=carrier_id,
#                 exclude_bill_id=exclude_bill_id,
#             )
#             return [row["id"] for row in rows]
#
#         # Must match the Cypher comparison below: toLower(trim(name)).
#         normalized_name = (carrier_name or "").strip().lower()
#         if not normalized_name:
#             return []
#         rows = await self._execute(
#             """
#             MATCH (fb:FreightBill {tenant_id: $tenant_id, bill_number_normalized: $bill_number_normalized})
#             WHERE fb.id <> $exclude_bill_id AND toLower(trim(fb.carrier_name)) = $carrier_name
#             RETURN fb.id AS id
#             """,
#             tenant_id=tenant_id,
#             bill_number_normalized=normalize_bill_number(bill_number),
#             carrier_name=normalized_name,
#             exclude_bill_id=exclude_bill_id,
#         )
#         return [row["id"] for row in rows]
