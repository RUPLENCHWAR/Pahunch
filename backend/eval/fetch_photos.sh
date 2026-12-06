#!/usr/bin/env bash
# 22 freely licensed photos from Wikimedia Commons, labels checked by eye (see ATTRIBUTION.md)
set -e
mkdir -p ~/pahunch-eval/photos/real && cd ~/pahunch-eval/photos/real
curl -sL -A PahunchEval/1.0 -o damaged_01.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b7/Damaged_fragile_parcel_delivered_to_doorstep.jpg/960px-Damaged_fragile_parcel_delivered_to_doorstep.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_02.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/04/Cimeti%C3%A8re_de_carton.jpg/960px-Cimeti%C3%A8re_de_carton.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_03.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/31/Damaged_FedEx_Box_-_Corner_Smashed_In_Cardboard_Shipping_Container_%2853371562280%29.jpg/960px-Damaged_FedEx_Box_-_Corner_Smashed_In_Cardboard_Shipping_Container_%2853371562280%29.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_04.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/6/65/Water-damaged_paper_collections-01.jpg/960px-Water-damaged_paper_collections-01.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_05.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a6/Crushed_Coca_Cola_can_can.jpg/960px-Crushed_Coca_Cola_can_can.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_06.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/4b/Crushed_Coke_Can_%283921080513%29.jpg/960px-Crushed_Coke_Can_%283921080513%29.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_07.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/8/89/Crushed_coka_cola_can.jpg/960px-Crushed_coka_cola_can.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_08.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/ef/Crushed_beer_can_on_asphalt.jpg/960px-Crushed_beer_can_on_asphalt.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_09.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/d/d4/CutCans.JPG/960px-CutCans.JPG'
curl -sL -A PahunchEval/1.0 -o damaged_10.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/5c/Surstr%C3%B6mming_bulged_can.jpg/960px-Surstr%C3%B6mming_bulged_can.jpg'
curl -sL -A PahunchEval/1.0 -o damaged_11.jpg 'https://upload.wikimedia.org/wikipedia/commons/e/ec/Old_milk_churn_-_geograph.org.uk_-_208541.jpg'
curl -sL -A PahunchEval/1.0 -o good_01.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3e/Fragile_Parcel_left_outside_door.jpg/960px-Fragile_Parcel_left_outside_door.jpg'
curl -sL -A PahunchEval/1.0 -o good_02.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/33/1_Satz_Unterbrecherkontakte%2C_SahiFa_Braunschweig%2C_AP3Q0084_edit.jpg/960px-1_Satz_Unterbrecherkontakte%2C_SahiFa_Braunschweig%2C_AP3Q0084_edit.jpg'
curl -sL -A PahunchEval/1.0 -o good_03.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/3/3e/2015-07-18_11.06.13_%EB%B0%95%EC%8A%A4_%EC%84%9C%EB%9E%8D_%EB%93%B1.jpg/960px-2015-07-18_11.06.13_%EB%B0%95%EC%8A%A4_%EC%84%9C%EB%9E%8D_%EB%93%B1.jpg'
curl -sL -A PahunchEval/1.0 -o good_04.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/4/49/A_mysterious_box..._%284253114519%29.jpg/960px-A_mysterious_box..._%284253114519%29.jpg'
curl -sL -A PahunchEval/1.0 -o good_05.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/7/7b/A_pile_of_boxes_containing_KOH_coconut.jpg/960px-A_pile_of_boxes_containing_KOH_coconut.jpg'
curl -sL -A PahunchEval/1.0 -o good_06.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/c/c8/20200417-FNS-LSC-0410_%2849785830128%29.jpg/960px-20200417-FNS-LSC-0410_%2849785830128%29.jpg'
curl -sL -A PahunchEval/1.0 -o good_07.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/1/1c/210128-F-NX530-2024.jpg/960px-210128-F-NX530-2024.jpg'
curl -sL -A PahunchEval/1.0 -o good_08.jpg 'https://upload.wikimedia.org/wikipedia/commons/5/52/ADSTAR.jpg'
curl -sL -A PahunchEval/1.0 -o good_09.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/5/52/Cunny_bag_method.Tamil_Nadu56.jpg/960px-Cunny_bag_method.Tamil_Nadu56.jpg'
curl -sL -A PahunchEval/1.0 -o good_10.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/e/ea/131_mNACTEC%2C_la_F%C3%A0brica_T%C3%A8xtil%2C_sacs_de_llana.jpg/960px-131_mNACTEC%2C_la_F%C3%A0brica_T%C3%A8xtil%2C_sacs_de_llana.jpg'
curl -sL -A PahunchEval/1.0 -o good_11.jpg 'https://thumb.wikimedia.org/wikipedia/commons/thumb/0/03/Grains_market_at_Dan_Daura_village%2C_Kaduna_State_01.jpg/960px-Grains_market_at_Dan_Daura_village%2C_Kaduna_State_01.jpg'
file * | sed 's/,.*//'
ls | wc -l
