from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class Category(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    CATEGORY_UNSPECIFIED: _ClassVar[Category]
    ELECTRONICS: _ClassVar[Category]
    APPAREL: _ClassVar[Category]
    GROCERY: _ClassVar[Category]
    INDUSTRIAL: _ClassVar[Category]
CATEGORY_UNSPECIFIED: Category
ELECTRONICS: Category
APPAREL: Category
GROCERY: Category
INDUSTRIAL: Category

class Product(_message.Message):
    __slots__ = ("id", "sku", "name", "price", "stock", "active", "category", "tags", "dims", "updated_at")
    ID_FIELD_NUMBER: _ClassVar[int]
    SKU_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    PRICE_FIELD_NUMBER: _ClassVar[int]
    STOCK_FIELD_NUMBER: _ClassVar[int]
    ACTIVE_FIELD_NUMBER: _ClassVar[int]
    CATEGORY_FIELD_NUMBER: _ClassVar[int]
    TAGS_FIELD_NUMBER: _ClassVar[int]
    DIMS_FIELD_NUMBER: _ClassVar[int]
    UPDATED_AT_FIELD_NUMBER: _ClassVar[int]
    id: int
    sku: str
    name: str
    price: float
    stock: int
    active: bool
    category: Category
    tags: _containers.RepeatedScalarFieldContainer[str]
    dims: Dimensions
    updated_at: int
    def __init__(self, id: _Optional[int] = ..., sku: _Optional[str] = ..., name: _Optional[str] = ..., price: _Optional[float] = ..., stock: _Optional[int] = ..., active: _Optional[bool] = ..., category: _Optional[_Union[Category, str]] = ..., tags: _Optional[_Iterable[str]] = ..., dims: _Optional[_Union[Dimensions, _Mapping]] = ..., updated_at: _Optional[int] = ...) -> None: ...

class Dimensions(_message.Message):
    __slots__ = ("width_cm", "height_cm", "depth_cm", "weight_kg")
    WIDTH_CM_FIELD_NUMBER: _ClassVar[int]
    HEIGHT_CM_FIELD_NUMBER: _ClassVar[int]
    DEPTH_CM_FIELD_NUMBER: _ClassVar[int]
    WEIGHT_KG_FIELD_NUMBER: _ClassVar[int]
    width_cm: float
    height_cm: float
    depth_cm: float
    weight_kg: float
    def __init__(self, width_cm: _Optional[float] = ..., height_cm: _Optional[float] = ..., depth_cm: _Optional[float] = ..., weight_kg: _Optional[float] = ...) -> None: ...

class ListRequest(_message.Message):
    __slots__ = ("limit", "category")
    LIMIT_FIELD_NUMBER: _ClassVar[int]
    CATEGORY_FIELD_NUMBER: _ClassVar[int]
    limit: int
    category: Category
    def __init__(self, limit: _Optional[int] = ..., category: _Optional[_Union[Category, str]] = ...) -> None: ...

class ListResponse(_message.Message):
    __slots__ = ("products", "total")
    PRODUCTS_FIELD_NUMBER: _ClassVar[int]
    TOTAL_FIELD_NUMBER: _ClassVar[int]
    products: _containers.RepeatedCompositeFieldContainer[Product]
    total: int
    def __init__(self, products: _Optional[_Iterable[_Union[Product, _Mapping]]] = ..., total: _Optional[int] = ...) -> None: ...

class GetRequest(_message.Message):
    __slots__ = ("id",)
    ID_FIELD_NUMBER: _ClassVar[int]
    id: int
    def __init__(self, id: _Optional[int] = ...) -> None: ...

class SearchRequest(_message.Message):
    __slots__ = ("query", "max_results", "category")
    QUERY_FIELD_NUMBER: _ClassVar[int]
    MAX_RESULTS_FIELD_NUMBER: _ClassVar[int]
    CATEGORY_FIELD_NUMBER: _ClassVar[int]
    query: str
    max_results: int
    category: Category
    def __init__(self, query: _Optional[str] = ..., max_results: _Optional[int] = ..., category: _Optional[_Union[Category, str]] = ...) -> None: ...

class CreateRequest(_message.Message):
    __slots__ = ("sku", "name", "price", "stock", "category", "tags")
    SKU_FIELD_NUMBER: _ClassVar[int]
    NAME_FIELD_NUMBER: _ClassVar[int]
    PRICE_FIELD_NUMBER: _ClassVar[int]
    STOCK_FIELD_NUMBER: _ClassVar[int]
    CATEGORY_FIELD_NUMBER: _ClassVar[int]
    TAGS_FIELD_NUMBER: _ClassVar[int]
    sku: str
    name: str
    price: float
    stock: int
    category: Category
    tags: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, sku: _Optional[str] = ..., name: _Optional[str] = ..., price: _Optional[float] = ..., stock: _Optional[int] = ..., category: _Optional[_Union[Category, str]] = ..., tags: _Optional[_Iterable[str]] = ...) -> None: ...
