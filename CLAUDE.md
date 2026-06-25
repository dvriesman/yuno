# Context Document: Kubo Market Payment Routing Engine & Simulator

## 1. Project Overview & Business Case
You are assisting Denny, an experienced Engineering Manager, in building a prototype Payment Routing Analysis and Simulation Engine for **Kubo Market**, a West African e-commerce marketplace operating across six countries: Nigeria, Ghana, Kenya, South Africa, Senegal, and Côte d'Ivoire.

Kubo Market processes **$18M in monthly payment volume** via the Yuno orchestration platform. The Head of Payments (Amara) needs to solve severe transaction authorization discrepancies across processors and test routing rule changes in a sandbox environment *before* changing live production configurations.

### Key Pain Points to Address
* **Authorization Discrepancies:** e.g., South Africa enjoys a 92% card authorization rate, while Nigeria drops to 68% using the exact same processor.
* **Risk Mitigation:** A historical blind change to Kenyan mobile money routing previously tanked their approval rates by 11%. 

---

## 2. Technical Stack & Architecture
To keep the prototype simple yet highly performant under heavy analytical manipulation, the stack is designated as:
* **Language:** Python 3.11+
* **Framework:** Flask (for REST API endpoints)
* **Data Processing:** Pandas & NumPy (for fast dataframe operations instead of database overhead)
* **Interactions:** Input/Output payloads are completely structured in JSON.


## Domain Background: Key Concepts

### Payment Orchestration & Smart Routing
Payment orchestration platforms like Yuno sit between merchants and multiple payment processors (Stripe, Adyen, Flutterwave, etc.). Instead of integrating with each processor individually, merchants integrate once with Yuno, which then routes transactions to the optimal processor.

Smart routing is the logic that decides which processor handles each transaction. Rules can be based on:

* Payment method (credit card, mobile money, bank transfer)
* Country/region
* Transaction amount
* Processor cost and performance
* Fallback chains (if Processor A fails, try Processor B)

### Authorization Rate
The authorization rate (or approval rate) is the percentage of payment attempts that successfully get approved by the payment processor and card issuer/payment provider. If you send 100 transactions and 85 get approved, your authorization rate is 85%.

Higher authorization rates = more revenue. A 5% improvement in auth rate can mean millions in recovered revenue for high-volume merchants.

Why Authorization Rates Vary
Auth rates differ by:

* Geography: Issuers in different countries have different risk tolerances
* Payment method: Mobile money (M-Pesa, MTN) may perform differently than international cards
* Processor: Some processors have better relationships with local banks/issuers
* Time and context: Fraud patterns, network issues, processor downtime

### Payment Methods in This Challenge
* Card: Visa/Mastercard credit/debit cards (international)
* Mobile Money: Services like M-Pesa (Kenya), MTN Mobile Money (Ghana/Nigeria) where users pay from mobile wallet balances
* Bank Transfer: Direct bank-to-merchant transfers (popular in South Africa with EFT)

### Transaction Statuses
Approved: Payment successfully authorized
Declined: Payment rejected (by issuer, processor, or fraud rules)
Pending: Awaiting final confirmation (common with async methods like bank transfers)

