-- Fix crammed ingredient-section-header lines that broke ingredient-coverage matching
-- (a header like "Dough:" had all its ingredients on the same line, instead of one per line)
-- for 8 recipes. See client/src/utils.js computeCoverage() header-line filter.

UPDATE recipes SET ingredients = '1.5 lb boneless, skinless chicken thighs
2 tbsp olive oil
2 tsp cumin, 2 tsp paprika, 1 tsp coriander, 1/2 tsp cinnamon, 1/2 tsp cayenne
3 cloves garlic, minced
Juice of 1 lemon
4 flatbreads or pitas
1 cucumber and 2 tomatoes, diced
Sauce:
1/2 cup plain Greek yogurt
2 tbsp tahini
1 tbsp lemon juice
Pickled red onions (thinly sliced onion + vinegar)' WHERE title = 'Grilled chicken shawarma platter';

UPDATE recipes SET ingredients = '2 cups all-purpose flour
2 tsp baking soda
1 tsp cinnamon
1/2 tsp salt
1 cup neutral oil
1 cup granulated sugar
1/2 cup brown sugar
4 eggs
3 cups grated carrots
1/2 cup chopped walnuts, optional
Frosting:
8 oz cream cheese, softened
1/2 cup plain Greek yogurt
1/4 cup butter, softened
2 cups powdered sugar' WHERE title = 'Carrot cake, Greek yogurt cream cheese frosting';

UPDATE recipes SET ingredients = 'Dough:
3 1/2 cups flour
1/4 cup sugar
2 1/4 tsp instant yeast
1 tsp salt
1 cup warm milk
1 egg
1/4 cup melted butter
Filling:
1/2 cup softened butter
3/4 cup brown sugar
2 tbsp cinnamon
Glaze:
1 cup powdered sugar
2 tbsp honey
2-3 tbsp milk' WHERE title = 'Cinnamon rolls with honey glaze';

UPDATE recipes SET ingredients = '1 lb phyllo dough, thawed according to package directions
1 cup butter, melted
2 cups chopped walnuts or pistachios
1 tsp cinnamon
Syrup:
3/4 cup honey
1/2 cup sugar
1/2 cup water
1 tbsp lemon juice' WHERE title = 'Honey baklava bars';

UPDATE recipes SET ingredients = '2 3/4 cups all-purpose flour
2 tsp cream of tartar
1 tsp baking soda
1/2 tsp salt
1 cup butter, softened
1 1/2 cups granulated sugar
2 eggs
1 tsp vanilla extract
For rolling:
1/4 cup sugar
2 tsp cinnamon
1 tsp ground cardamom' WHERE title = 'Cardamom snickerdoodles';

UPDATE recipes SET ingredients = 'Dough:
3 1/4 cups flour
1/4 cup sugar
2 1/4 tsp instant yeast
1 tsp salt
3/4 cup warm milk
2 eggs
1/2 cup softened butter, cut into pieces
Filling:
6 oz dark chocolate, melted
1/4 cup butter, melted
1/3 cup cocoa powder
1/3 cup sugar
Syrup:
1/4 cup sugar
1/4 cup water' WHERE title = 'Chocolate babka';

UPDATE recipes SET ingredients = '8 oz rice noodles
1 lb shrimp, peeled and deveined
2 tbsp neutral oil, divided
2 eggs, beaten
2 cloves garlic, minced
2 cups bean sprouts
3 green onions, chopped
1/4 cup crushed peanuts
Lime wedges
Sauce:
3 tbsp fish sauce
3 tbsp brown sugar
2 tbsp rice vinegar
1 tbsp tamarind paste or extra lime juice' WHERE title = 'Shrimp pad thai';

UPDATE recipes SET ingredients = '1.5 lb boneless, skinless chicken thighs
2 tbsp olive oil
2 tsp ground cumin
2 tsp paprika
1 tsp ground coriander
1/2 tsp cinnamon
1/2 tsp cayenne
3 cloves garlic, minced
Juice of 1 lemon
Cooked rice or couscous, for serving
Sauce:
1/2 cup plain Greek yogurt
2 tbsp tahini
1 tbsp lemon juice
1 clove garlic minced
water to thin
Chopped cucumber, tomato, and parsley, for topping' WHERE title = 'Chicken shawarma bowls, yogurt-tahini sauce';

