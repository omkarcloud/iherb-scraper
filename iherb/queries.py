"""The GraphQL operations sent to graphql-catalog.app.iherb.com.

Introspection is off there; the selections below name every field the
site's schema was found to offer for a product and a brand (mapped from its
validation errors, 2026-12-02), since a selection returns nothing it was not
asked for. Left out on purpose: `inventory.warehouses` (the stock of each
warehouse: the page shows none of it), the per-language name tables
(`languages` of a brand, a category, an attribute: the call is answered in
the language it names), and the colour codes of a flag.

`products` takes ids OR product codes, never both ("Specify only one of the
params"), and at most 200 of them.

A brand has two category rows of its own and the call answers either one
as `category` (936 with the brand's text, or 104382 without, for NOW
Foods): the brand's text is therefore read from `categories`, where its own
row (type 3) always stands first with it.
"""

_PRICE = "value formatted discountPercentage pricePerUnit { imperial metric }"

PRODUCT_FIELDS = """
id name label labels productName url urlName partNumber formattedPartNumber brandCode groupId
packageQuantity isAvailableToPurchase isExclusive hidePrice ratingUrl reviewUrl flags
status { code isNew }
brand { code name label url brandLogoUrl description isExclusive isDisabled categoryId
        category { id name url urlName } }
content { description ingredients suggestedUse supplementFacts warnings }
specification { dimensions height length width weight potency quantity }
inventory { hasStock stock expirationDate isExpressDelivery
            backInStockDate { raw showBackStoreDate date { value formatted } } }
images(size: "") { primary list }
ugc { reviews { averageRating averageStar count } }
price {
  discountType discountPercentage discountDisplayType discountMessage isInCartDiscount appliedPromoCodeMessage
  list { %(price)s }
  discount { %(price)s }
  sale { %(price)s }
  subscription { %(price)s }
  discountAmount { value formatted }
  saleDiscountAmount { value formatted }
  volumes { %(price)s }
  subscriptionWithVolumeDiscount { %(price)s }
}
discounts {
  type
  special { count discountPercentage discountPrice isInCartDiscount }
  trial { discountPercentage discountPrice isInCartDiscount }
  autoApplyPromo { type promoCode discountPercentage discountPrice endDate isInCartDiscount }
  manualPromo { discountPercentage discountPrice isMapPrice }
  publicPCode { promoCode discountPercentage message }
  bogo { id type title url discountPercentage }
  volumes { discountPercentage discountPrice isInCartDiscount }
  subscription { discountPercentage discountPrice content { message } }
}
tag { categories { id name url urlName type rank }
      attributeValues { id name label url iconUrl attribute { id name label } } }
attributes { attributeId attribute { id name label type } attributeValue { id name label url } }
ranking { byCategory { rank category { id name url urlName } } }
visibility { countryCode visible }
seo { metaDescription tag }
iherbChoice { id name url partNumber }
productGroupings(excludeRestrictedProducts: true, isAvailableToPurchase: true) {
  id useThumbnail
  attribute { id name label }
  productGroupingValues {
    isSelected isAvailable selectedStatus productUrl isBestValue
    attributeValue { id name label }
    product { id label partNumber isAvailableToPurchase
              inventory { hasStock }
              images(size: "") { primary }
              price { isInCartDiscount list { value formatted } discount { value formatted } } }
  }
}
documents { type subtypeId subtypeName label certificateUrls expirationDate }
productFlags { flag displayName imageUrl url }
attributeTags { name tags { attribute { id label }
                            attributeValues(isDisabled: false) { id iconName label url } } }
""" % {"price": _PRICE}

PRODUCTS = """
query Products($ids: [Int!], $codes: [String!]) {
  products(input: { ids: $ids, partNumbers: $codes }) { %s }
}
""" % PRODUCT_FIELDS

# A product code -> its id (reviews, questions and the product page are keyed by id).
PRODUCT_IDS = """
query ProductIds($ids: [Int!], $codes: [String!]) {
  products(input: { ids: $ids, partNumbers: $codes }) { id partNumber formattedPartNumber name url }
}
"""

BRAND = """
query Brand($code: String!) {
  brand(code: $code) {
    code name label url brandLogoUrl description isExclusive isDisabled categoryId
    category { id name label url urlName type description
               content { description metaDescription tag keywords } }
    categories { id name url urlName type content { description } }
  }
}
"""
