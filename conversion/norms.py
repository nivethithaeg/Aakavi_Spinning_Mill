from doubling.norms import Norm

from .models import ConversionRecord, ConversionWastage

CONVERSION_NORM = Norm("3", ConversionRecord, ConversionWastage, "conversion_wastage_list")
