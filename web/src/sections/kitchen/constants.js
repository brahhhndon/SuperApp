// Ported verbatim from recipe-box.html.
export const CATS = ['Dinner', 'Component', 'Baking', 'Dessert', 'Meal prep', 'Side', 'Breakfast', 'Entertaining', 'Drinks'];
export const STATUSES = ['Idea', 'Want to try', 'Make this week', 'In rotation', 'Retired'];
export const CUISINES = ['Asian', 'Mexican / Southwestern', 'Mediterranean', 'Italian', 'Indian', 'American', 'French', 'Middle Eastern', 'Other'];
export const PROTEINS = ['Chicken', 'Salmon', 'Shrimp', 'Other seafood', 'Beef', 'Pork', 'Turkey', 'Vegetarian', 'Tofu', 'n/a'];
export const EQUIPMENT = ['Grill', 'Oven', 'Stovetop', 'Air Fryer', 'Sous Vide', 'Instant Pot', 'Slow Cooker', 'Mixer', 'Cast Iron'];

export const VEG_PICKS = ['kale', 'swiss chard', 'collards', 'spinach', 'arugula', 'lettuce', 'cabbage', 'bok choy',
  'broccoli', 'broccolini', 'cauliflower', 'brussels sprouts', 'kohlrabi', 'carrots', 'beets', 'radishes',
  'turnips', 'parsnips', 'potatoes', 'sweet potatoes', 'winter squash', 'butternut squash', 'delicata squash',
  'zucchini', 'summer squash', 'cucumbers', 'tomatoes', 'peppers', 'eggplant', 'corn', 'green beans', 'snap peas',
  'asparagus', 'fennel', 'leeks', 'scallions', 'garlic scapes', 'mushrooms', 'celery', 'herbs'];
export const PROTEIN_PICKS = ['chicken breasts', 'chicken thighs', 'ground chicken', 'ground turkey', 'salmon',
  'shrimp', 'white fish', 'ground beef', 'pork chops', 'sausage', 'tofu', 'chickpeas', 'white beans', 'black beans'];

export const emptyRecipe = () => ({
  title: '', cat: 'Dinner', status: 'Want to try', cuisine: 'Other', protein: 'n/a',
  prepTime: 15, cookTime: 30, passiveTime: 0, passiveWhy: '', servings: 4, difficulty: 'Easy',
  equipment: [], tools: [], rating: 0, fav: false, url: '', notes: '', swaps: '',
  timeSaver: '', ingredients: '', instructions: '', steps: [],
});
