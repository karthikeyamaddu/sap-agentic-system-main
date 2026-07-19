# sales OData Service Report

## Overview

- Entity sets: 6
- Entity types: 6
- Fields: 231
- Complex types: 1
- Enum types: 0
- Actions: 0
- Functions: 0

## Entity Registry

| Entity | Entity Set | Keys | Fields | Navigation | GET |
| --- | --- | --- | ---: | --- | --- |
| SalesOrderItemPartner_Type | SalesOrderItemPartner | SalesOrder, SalesOrderItem, PartnerFunction | 8 | _Item, _SalesOrder | yes |
| SalesOrderItemPricingElmnt_Type | SalesOrderItemPricingElement | SalesOrder, SalesOrderItem, PricingProcedureStep, PricingProcedureCounter | 26 | _Item, _SalesOrder | yes |
| SalesOrderItem_Type | SalesOrderItem | SalesOrder, SalesOrderItem | 80 | _ItemPartner, _ItemPricingElement, _SalesOrder | yes |
| SalesOrderPartner_Type | SalesOrderPartner | SalesOrder, PartnerFunction | 7 | _SalesOrder | yes |
| SalesOrderPricingElement_Type | SalesOrderPricingElement | SalesOrder, PricingProcedureStep, PricingProcedureCounter | 25 | _SalesOrder | yes |
| SalesOrder_Type | SalesOrder | SalesOrder | 85 | _Item, _Partner, _PricingElement | yes |

## Actions

No operations discovered.

## Functions

No operations discovered.

## Capabilities

| Entity | GET | POST | PATCH | DELETE |
| --- | --- | --- | --- | --- |
| SalesOrderItemPartner_Type | yes | yes | yes | yes |
| SalesOrderItemPricingElmnt_Type | yes | yes | yes | yes |
| SalesOrderItem_Type | yes | yes | yes | yes |
| SalesOrderPartner_Type | yes | yes | yes | yes |
| SalesOrderPricingElement_Type | yes | yes | yes | yes |
| SalesOrder_Type | yes | yes | yes | yes |
