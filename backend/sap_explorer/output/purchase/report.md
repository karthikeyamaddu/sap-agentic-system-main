# purchase OData Service Report

## Overview

- Entity sets: 13
- Entity types: 13
- Fields: 602
- Searchable field index entries: 469
- Entity aliases: 42
- Complex types: 1
- Enum types: 0
- Actions: 0
- Functions: 0

## Entity Registry

| Entity | Entity Set | Keys | Fields | Navigation Targets | GET |
| --- | --- | --- | ---: | --- | --- |
| POInvoicingPlanItem_Type | PurchaseOrderInvoicingPlanItem | PurchaseOrder, PurchaseOrderItem, InvoicingPlanItem, InvoicingPlan | 14 | _PurchaseOrder → PurchaseOrder, _PurchaseOrderInvoicingPlan → PurchaseOrderInvoicingPlan, _PurchaseOrderItem → PurchaseOrderItem | yes |
| POSubcontractingComponent_Type | POSubcontractingComponent | PurchaseOrder, PurchaseOrderItem, ScheduleLine, ReservationItem, RecordType | 57 | _PurchaseOrder → PurchaseOrder, _PurchaseOrderItem → PurchaseOrderItem, _ScheduleLine → PurchaseOrderScheduleLine | yes |
| PurOrderItemDeliveryAddress_Type | PurOrderItemDeliveryAddress | PurchaseOrder, PurchaseOrderItem, DeliveryAddressID | 49 | _PurchaseOrder → PurchaseOrder, _PurchaseOrderItem → PurchaseOrderItem | no |
| PurOrderItemPricingElement_Type | PurOrderItemPricingElement | PurchaseOrder, PurchaseOrderItem, PricingDocument, PricingDocumentItem, PricingProcedureStep, PricingProcedureCounter | 81 | _PurchaseOrder → PurchaseOrder, _PurchaseOrderItem → PurchaseOrderItem | yes |
| PurchaseOrderAccountAssignment_Type | PurchaseOrderAccountAssignment | PurchaseOrder, PurchaseOrderItem, AccountAssignmentNumber | 58 | _PurchaseOrder → PurchaseOrder, _PurchaseOrderItem → PurchaseOrderItem | yes |
| PurchaseOrderInvoicingPlan_Type | PurchaseOrderInvoicingPlan | PurchaseOrder, PurchaseOrderItem, InvoicingPlan | 12 | _POInvoicingPlanItem → PurchaseOrderInvoicingPlanItem, _PurchaseOrder → PurchaseOrder, _PurchaseOrderItem → PurchaseOrderItem | yes |
| PurchaseOrderItemNote_Type | PurchaseOrderItemNote | PurchaseOrder, PurchaseOrderItem, TextObjectType, Language | 6 | _PurchaseOrder → PurchaseOrder, _PurchaseOrderItem → PurchaseOrderItem | yes |
| PurchaseOrderItem_Type | PurchaseOrderItem | PurchaseOrder, PurchaseOrderItem | 163 | _DeliveryAddress → PurOrderItemDeliveryAddress, _PurchaseOrder → PurchaseOrder, _PurchaseOrderInvoicingPlan → PurchaseOrderInvoicingPlan, _PurchaseOrderItemNote → PurchaseOrderItemNote, _PurchaseOrderScheduleLineTP → PurchaseOrderScheduleLine, _PurOrdAccountAssignment → PurchaseOrderAccountAssignment, _PurOrdPricingElement → PurOrderItemPricingElement | yes |
| PurchaseOrderNote_Type | PurchaseOrderNote | PurchaseOrder, TextObjectType, Language | 4 | _PurchaseOrder → PurchaseOrder | yes |
| PurchaseOrderPartner_Type | PurchaseOrderPartner | PurchaseOrder, PartnerFunction | 15 | _PurchaseOrderTP → PurchaseOrder | no |
| PurchaseOrderScheduleLine_Type | PurchaseOrderScheduleLine | PurchaseOrder, PurchaseOrderItem, ScheduleLine | 28 | _PurchaseOrder → PurchaseOrder, _PurchaseOrderItem → PurchaseOrderItem, _SubcontractingComponent → POSubcontractingComponent | yes |
| PurchaseOrderSupplierAddress_Type | PurchaseOrderSupplierAddress | SupplierAddressID, PurchaseOrder | 48 | _PurchaseOrderTP → PurchaseOrder | no |
| PurchaseOrder_Type | PurchaseOrder | PurchaseOrder | 67 | _PurchaseOrderItem → PurchaseOrderItem, _PurchaseOrderNote → PurchaseOrderNote, _PurchaseOrderPartner → PurchaseOrderPartner, _SupplierAddress → PurchaseOrderSupplierAddress | yes |

## Property Metadata Summary

| Entity | Total Fields | Nullable | Non-Nullable | String | Numeric | Date/Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| POInvoicingPlanItem_Type | 14 | 3 | 11 | 9 | 1 | 3 |
| POSubcontractingComponent_Type | 57 | 2 | 55 | 33 | 13 | 3 |
| PurOrderItemDeliveryAddress_Type | 49 | 0 | 49 | 47 | 0 | 0 |
| PurOrderItemPricingElement_Type | 81 | 2 | 79 | 54 | 16 | 1 |
| PurchaseOrderAccountAssignment_Type | 58 | 3 | 55 | 47 | 4 | 3 |
| PurchaseOrderInvoicingPlan_Type | 12 | 2 | 10 | 9 | 0 | 2 |
| PurchaseOrderItemNote_Type | 6 | 0 | 6 | 6 | 0 | 0 |
| PurchaseOrderItem_Type | 163 | 4 | 159 | 111 | 29 | 4 |
| PurchaseOrderNote_Type | 4 | 0 | 4 | 4 | 0 | 0 |
| PurchaseOrderPartner_Type | 15 | 1 | 14 | 13 | 0 | 1 |
| PurchaseOrderScheduleLine_Type | 28 | 9 | 19 | 11 | 2 | 14 |
| PurchaseOrderSupplierAddress_Type | 48 | 0 | 48 | 46 | 0 | 0 |
| PurchaseOrder_Type | 67 | 7 | 60 | 46 | 8 | 7 |

## Actions

No operations discovered.

## Functions

No operations discovered.

## Capabilities

| Entity | GET | POST | PATCH | DELETE |
| --- | --- | --- | --- | --- |
| POInvoicingPlanItem_Type | yes | yes | yes | yes |
| POSubcontractingComponent_Type | yes | yes | yes | yes |
| PurOrderItemDeliveryAddress_Type | no | yes | yes | yes |
| PurOrderItemPricingElement_Type | yes | yes | yes | yes |
| PurchaseOrderAccountAssignment_Type | yes | yes | yes | yes |
| PurchaseOrderInvoicingPlan_Type | yes | yes | yes | yes |
| PurchaseOrderItemNote_Type | yes | yes | yes | yes |
| PurchaseOrderItem_Type | yes | yes | yes | yes |
| PurchaseOrderNote_Type | yes | yes | yes | yes |
| PurchaseOrderPartner_Type | no | yes | yes | yes |
| PurchaseOrderScheduleLine_Type | yes | yes | yes | yes |
| PurchaseOrderSupplierAddress_Type | no | yes | yes | yes |
| PurchaseOrder_Type | yes | yes | yes | yes |
